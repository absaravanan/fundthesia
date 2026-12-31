# Agent harness benchmark: how 20 popular repos build their harness (2026-11-13)

**Purpose.** Compare *how* each repo we deep-dived (see [agent_prior_art/deep/](agent_prior_art/deep/)) builds its agent harness: orchestration, sub-agents, tools, data sources and connectors, prompts, features, metrics, evals and data/state. This is the input to [../design/HARNESS_ARCHITECTURE.md](../design/HARNESS_ARCHITECTURE.md), the redesigned ather harness for fund insights.

**Sources.** Code-level notes in `agent_prior_art/deep/*.md` (read 2026-11-13; nothing was run), the 120-repo sweep in [12_github_agent_prior_art.md](12_github_agent_prior_art.md), and the component catalogue in [13_repo_components.md](13_repo_components.md). Star counts are from 2026-11-12/13. "RCnn" refers to component numbers in file 13.

**The 20 repos, by archetype:**

| Archetype | Repos | What the "harness" really is |
|---|---|---|
| **A. Firm-simulation decision engines** | TradingAgents (122k★), ai-hedge-fund (65k★), Vibe-Trading (38k★), FinRobot V2 (8k★) | Role graph or pipeline that turns a *given ticker* into a decision |
| **B. Vendor reference agents** | anthropics/financial-services (41k★), Dexter (28k★), OpenAI financial_research_agent (SDK 31k★), Google ADK financial-advisor (11k★) | Orchestrator + specialist sub-agents; templates, not products |
| **C. Agent runtimes / research loops** | deepagents (31k★), GPT-Researcher (31k★), open_deep_research (13k★), paper-qa (10k★), RD-Agent (15k★), Trading-R1 terminal (0.7k★) | General loop machinery: planning, fan-out, context, citations, hypothesis loops |
| **D. Scheduled digest / alert pipelines** | daily_stock_analysis (71k★), TrendRadar (64k★), changedetection.io (36k★), zotero-arxiv-daily (6k★) | Cron → fetch → LLM filter/summarise → push; mostly no agent loop |
| **E. Data + MCP platforms** | OpenBB (75k★), edgartools (3k★) | Typed data layer exposed as tools/MCP |

---

## 1. Orchestration and control flow

| Repo | Framework | Control pattern | Who decides the flow | Bounds / stop conditions | Parallelism |
|---|---|---|---|---|---|
| **TradingAgents** | LangGraph `StateGraph` | Fixed DAG: 4 analyst subgraphs ∥ → bull⇄bear debate → research manager → trader → 3-way risk debate → PM | Graph (code) | `max_tool_rounds=20` + forced `wrap_up` turn; debate `count ≥ 2×rounds` | Analysts in parallel; memory-settlement node in parallel |
| **ai-hedge-fund** | None (rewrote away from LangGraph) | Deterministic pipeline `assess → construct → risk → validate → DecisionRecord`; LLM personas are just one `AlphaModel` | Code | Clock decides what may be seen; kill switch file | Per-ticker/per-model |
| **Vibe-Trading** | LangChain/LangGraph + own runtime | Single ReAct loop for chat; **Swarm**: YAML preset = agents + task DAG, run layer by layer | YAML DAG (code) + ReAct inside nodes | `max_iterations: 50`, `timeout_seconds: 1800`, `max_retries: 1` per agent | Threads within a topological layer |
| **FinRobot V2** | pydantic-ai | `PipelineStep` runner: execute → store → validate → retry/degrade; 8-step equity pipeline | Code | `deterministic` (no retry), `critical` (abort), `derived_keys` rollback | Sequential |
| **anthropic FS** | Claude Managed Agents | Orchestrator + **depth-1** callable sub-agents per cookbook | Orchestrator LLM | Draft-only; "stop and surface for review" | Sub-agents per call |
| **Dexter** | LangChain JS, own loop | Single ReAct async generator; optional `spawn_subagent` | LLM | `DEFAULT_MAX_ITERATIONS=10`; soft per-tool cap 3 | `concurrencySafe` tool batches |
| **OpenAI FRA** | OpenAI Agents SDK | Code manager: plan → search fan-out → write (agents-as-tools) → verify → revise once → fail closed | Code | Plan truncated to 15 searches **in code**; 1 revision | `asyncio` fan-out |
| **Google ADK** | ADK `LlmAgent` | Coordinator with 4 `AgentTool`s following a conversational script | Coordinator prompt | None in code | None |
| **deepagents** | langchain `create_agent` + middleware | ReAct + `task` tool sub-agents + virtual FS | LLM | `recursion_limit=9999`, **no budget** | Parallel `task` calls; async remote sub-agents |
| **GPT-Researcher** | Plain Python (+ LangGraph `multi_agents/`) | Plan → N sub-queries → concurrent search/scrape/select → one report call; breadth×depth recursion | Code + planner LLM | breadth 4, depth 2, halving per level | `asyncio` per sub-query |
| **open_deep_research** | LangGraph | clarify → brief → supervisor ⇄ ≤5 researcher subgraphs → compress → report | Supervisor LLM within a code graph | `max_researcher_iterations=6`, `max_react_tool_calls=10`, overflow calls get an error message | `asyncio.gather` of researchers |
| **paper-qa** | aviary environment | Tool-selector agent over `paper_search / gather_evidence / gen_answer / complete`, or a fixed "fake" agent | LLM or code | `max_answer_attempts`; status line fed back | Evidence map over chunks |
| **RD-Agent** | Own `LoopBase` metaclass | propose → code (CoSTEER inner loop) → run (Docker Qlib) → feedback → record | Code loop; LLM decides SOTA (anti-pattern) | Loop count; parallel loops capped | Parallel loops |
| **Trading-R1 terminal** | Own runtime | ReAct loop with `dispatch`, `context_budget`, `auto_compact`; skills declare `requires_tools` | LLM | Context budget | Tool dispatch |
| **daily_stock_analysis** | litellm + own orchestrator | Per-stock pipeline (8 steps); agent mode `quick/standard/full/specialist` | Code; mode chosen by cost | 600 s pipeline budget; per-agent timeouts | Per stock |
| **TrendRadar** | Plain Python | collect → persist → filter (keyword/AI) → weight → new-detect → render → dispatch | Code | Period ledger (`once: push`) | Per platform |
| **changedetection.io** | Flask + gevent workers | Watch tick → fetch → processor → LLM intent gate → notify | Code | Per-watch interval + jitter; budget action | Worker pool |
| **zotero-arxiv-daily** | GitHub Actions cron | retrieve → rerank → TL;DR per paper → email | Code | `max_paper_num=100` | Sequential (anti-pattern) |
| **OpenBB / edgartools** | n/a (data platforms) | Server-side `run_pipeline` DAG tool (OpenBB) | Caller | Row caps, truncation flags | — |

**Finding.** The best-engineered finance systems moved **flow control out of the LLM**: ai-hedge-fund deleted its LangGraph agent graph, FinRobot V2 and OpenAI FRA are code-driven pipelines with LLM steps, and daily_stock_analysis picks agent depth by cost. LLM-driven routing survives only where the task is open-ended (deep research, chat), and even there the good ones cap fan-out and rounds **in code** (ODR, OpenAI FRA, TradingAgents).

---

## 2. Sub-agents: roles, isolation, hand-off

| Repo | Sub-agents | Depth | Context isolation | Return contract | Tool scoping | Model per role |
|---|---|---|---|---|---|---|
| **TradingAgents** | market, social, news, fundamentals analysts; bull, bear, research mgr, trader, 3 risk debaters, PM, reflector (~12) | 1 (graph nodes) | Analyst = own subgraph; private messages; only `report_key` reaches parent | Free text reports; PM/RM/Trader are Pydantic (`PortfolioDecision`…) | Per analyst tool set | quick vs deep tier (deep only RM + PM) |
| **ai-hedge-fund** | Buffett/Munger/Graham/Lynch/Druckenmiller personas + quant models | 0 (single calls) | Total (no shared state) | `Signal(value∈[-1,1], reasoning, abstained)` | No tools | Configurable |
| **Vibe-Trading** | 30 swarm presets (investment committee, earnings desk, war room…) | 1 per layer | Upstream summaries injected under named keys (`input_from`) | Report files + summary | Tool **allow-list** per agent (but bash/write) | Per preset |
| **FinRobot V2** | data, analysis, modeling, synthesis, report (+ bull/bear/judge prompts not wired) | 1 | Pipeline state | Typed step outputs; numeric claims | **Only `data` agent has a tool** | One model for all (anti-pattern) |
| **anthropic FS** | e.g. earnings-reviewer: `transcript-reader`, `model-updater`, `note-writer` | **1, enforced** | Reader sees untrusted text and nothing else | Reader: schema JSON with length + charset caps | **Trust tiers**: reader (Read/Grep), updater (trusted MCP), writer (only Write, no connectors) | Per agent yaml |
| **Dexter** | general-purpose, research, analysis | 1 (`spawn_subagent` banned in children) | Fresh context, read-only tools | Final message verbatim ("findings, not what you did") | Read-only allow-list | Same |
| **OpenAI FRA** | planner, search, fundamentals, risk, writer, verifier | 1 | Specialists see only what the writer passes | `as_tool(custom_output_extractor)` returns `.summary` only | Search agent has WebSearch | o3-mini planner; rest one model |
| **Google ADK** | data, trading, execution, risk analysts | 1 | Session state via `output_key`, referenced in prose | Markdown | `google_search` for data analyst only | One model |
| **deepagents** | Any `SubAgent` / `CompiledSubAgent`; auto general-purpose | 1 (+ async remote) | **Strong**: `messages`, `todos`, `structured_response` never cross | One `ToolMessage`: JSON of `response_format` or last AI text | Per sub-agent tools, permissions, `interrupt_on` | Per sub-agent model |
| **GPT-Researcher** | Persona chosen by LLM; child researchers in deep mode; LangGraph editor/reviewer/fact-checker | 1–2 | Shared `visited_urls` only | Context string | Shared | strategic / smart / fast LLM |
| **open_deep_research** | supervisor + researchers | 1 | Researcher gets only its topic | Compressed findings + `### Sources` | Search + MCP + `think_tool` | summarization / research / compression / final |
| **paper-qa** | none (tools) | 0 | — | `Context{id, summary, score}` | — | summary_llm vs llm |
| **RD-Agent** | hypothesis gen, coder, runner, feedback | 1 | Trace rendered into prompts | `Hypothesis`, `ExperimentFeedback` | Coder runs in Docker | litellm per role |
| **daily_stock_analysis** | technical, intel, risk, decision, skill agents | 1 | Orchestrator state | Typed opinions; **risk veto/downgrade table** | Per agent | One |

**Finding.** Converged design: **orchestrator + depth-1 specialists, isolated context, structured return, per-agent tool allow-list, per-role model tier.** The two genuinely new ideas are Anthropic's **trust tiers** (the reader of untrusted text has no tools and returns capped JSON; only one leaf may write) and daily_stock_analysis's **typed one-way risk veto** (`buy→hold`, never `hold→buy`). Debate and persona agents add 10+ calls per decision and **no repo publishes an ablation**.

---

## 3. Tools and tool design

| Repo | Tool surface | Notable mechanics |
|---|---|---|
| **TradingAgents** | LangChain tools over 7 data vendors | `trade_date` injected via `InjectedState`, clamped by `as_of()`; `coverage_gap()` placeholder instead of empty list (RC1) |
| **ai-hedge-fund** | None for the LLM | Data is prefetched into a date-free `FundamentalsSnapshot.render()` (cache-friendly) |
| **Vibe-Trading** | 81 MCP tools (FastMCP), backtest sandbox, bash/write | JSON envelope `_json_ok/_json_error`; deny-prefix middleware; Host/Origin guard; `cap_rows` (RC44); shell off by default |
| **FinRobot V2** | 1 data tool + 26 compute operators + 6 audit operators | ADR: "operators: NO data-fetch I/O"; `fetch_canonical` stamps provenance |
| **anthropic FS** | Read/Grep/Glob/Write + commercial MCP (FactSet, S&P, PitchBook…) | Read-only connectors; writer can't open source docs |
| **Dexter** | Registry `{name, description (when / when-not), compactDescription, concurrencySafe}` | **LLM-routed meta-tool** `get_financials` hides ~10 endpoints; permission engine |
| **OpenAI FRA** | WebSearchTool; specialists as tools | Sources taken from API annotations, never model text; no-source results dropped |
| **deepagents** | `ls/read_file/write_file/edit_file/glob/grep/execute`, `task`, skills | Results > 20k tokens evicted to `/large_tool_results/` with pointer; path permissions allow/deny/interrupt |
| **GPT-Researcher** | Retriever plugins (entry points), scrapers, MCP retriever | LLM pre-selects k=3 MCP tools; `requires_scraping` flag |
| **open_deep_research** | Search APIs, MCP, `think_tool` (no-op reflection) | Pydantic models as tools (`ConductResearch`, `ResearchComplete`) |
| **paper-qa** | `paper_search`, `gather_evidence`, `gen_answer`, `complete` | Status string with evidence count and **$ cost** after every call; docstrings encode policy |
| **Trading-R1** | 68 tools (data/compute/web/core) | Dispatcher assigns evidence IDs; `prev:e7.path` passes values without re-typing (RC48) |
| **OpenBB** | Every REST route → MCP tool | Category gating + `available_tools()` **progressive disclosure**; `run_pipeline` server-side DAG; schema compression |
| **edgartools** | 13 MCP tools | `to_context(minimal/standard/full)` tiered verbosity; explicit truncation fields |
| **changedetection.io** | ~33 MCP tools | Each declared `READ_ONLY` or `WRITE`; per-area permission grids |
| **TrendRadar** | ~25 MCP tools | `resolve_date_range` tool so the model never computes dates |

**Finding.** Good tool design in finance = (1) **the harness, not the model, controls dates, IDs and provenance** (TradingAgents, Trading-R1, OpenAI FRA); (2) **compute is code, exposed as operators** (FinRobot); (3) **small visible tool surface** via meta-tools or progressive disclosure (Dexter, OpenBB); (4) **every tool declares read vs write** (changedetection, Vibe-Trading).

---

## 4. Data sources and connectors

| Repo | Sources | Connector abstraction | Failure / fallback | Point-in-time |
|---|---|---|---|---|
| **TradingAgents** | Yahoo, Alpha Vantage, SEC EDGAR, FRED, Reddit, StockTwits, Polymarket | Vendor modules + `route_to_vendor` | Typed errors: unavailable / not-configured / no-data; configured chain only | **As-filed EDGAR** (`_as_of`), clamped windows |
| **ai-hedge-fund** | Financial Datasets (paid) | `data/client.py` + disk cache | **Fail loud** on data errors | Clock + snapshot hash |
| **Vibe-Trading** | yfinance, akshare, tushare, ccxt, Stooq, Tiingo, FMP… | `loaders/registry.py` `FALLBACK_CHAINS[market]` | Ordered by ban-risk then quality; provenance-pinned sources never degrade | Signal-timing AST check |
| **FinRobot V2** | yfinance, FMP, edgartools | `data_layer.fetch_canonical` | Payment-required classified | — |
| **anthropic FS** | 12 commercial MCP endpoints | `.mcp.json` per vertical | — | Freshness rule in prompt |
| **Dexter** | Financial Datasets, Exa, Tavily, Playwright | Tool modules | — | — |
| **daily_stock_analysis** | efinance, akshare, tushare, baostock, yfinance, longbridge; 7 search providers | `DataFetcherManager` + circuit breaker; key pool per provider | Falls through on **empty**, not just error | Undated results dropped |
| **TrendRadar** | NewsNow API, RSS | fetchers | Silent catch-all (anti-pattern) | Rank timeline per crawl |
| **changedetection.io** | Any web page (requests/Playwright) | Fetcher + processor plugins | Checksum skip | Snapshot history |
| **paper-qa** | Local PDFs; Crossref, S2, OpenAlex, Unpaywall, Retraction Watch | Metadata clients | — | — |
| **OpenBB** | ~20 free providers (FRED, SEC, CBOE, Nasdaq…) | **Fetcher TET** (`transform_query → extract → transform_data`) + 181 standard models | Provider enum arg | — |
| **edgartools** | SEC EDGAR (feed, 8-K items, S-1/DRS, Form D/4, XBRL) | Typed filing objects | Rate limit 9 req/s per process | Filing dates |

**ather today** already exceeds every repo here on connector *infrastructure* (spec → check → discover → incremental read, cursors after commit, DLQ, budgets, ~20 types). What it lacks from the field: **as-filed / available_at semantics end to end, standard models per data family (OpenBB TET), and fall-through-on-empty with typed errors.**

---

## 5. Prompts and output contracts

| Repo | Where prompts live | Output contract | Notable prompt patterns |
|---|---|---|---|
| **TradingAgents** | Python strings | Pydantic with field descriptions as instructions | Anti-fence-sitting rating rule; lessons injected only if present |
| **ai-hedge-fund** | Persona modules + `llm/contract.py` | JSON `{signal, confidence, reasoning}`, parse → abstain | Confidence bands; "treat latest filing date as the present"; **contract version in cache key**; blind mode |
| **Vibe-Trading** | YAML presets | Required-outputs list | "There is no DCF engine here, do NOT report a DCF" — don't claim missing capabilities |
| **FinRobot V2** | `instructions/*.md` | Numeric claims, contract clauses | **STRICT NUMERIC DISCIPLINE** whitelist appended last; evidence-ID instead of numbers; one constant shared by prompt and backstop |
| **anthropic FS** | `SKILL.md` single source + sync + drift check | `{claim, source}` JSON, capped | `[UNSOURCED]` token; morning note; thesis tracker; catalyst calendar |
| **Dexter** | Prompts + `SKILL.md` | Free text | Sentinels `HEARTBEAT_OK`, `NO_MEMORY_TO_FLUSH`; write-memo falsifiers "*Wrong if…*"; 9-section compaction keeping all numbers |
| **OpenAI FRA** | Agent instructions | Pydantic per agent; `VerificationResult{issues[category]}` | Plan items carry a `reason`; `research_cutoff` passed to writer and verifier |
| **Google ADK** | `prompt.py` per agent | Markdown | I/O contract: role, tool usage, typed inputs w/ defaults, mandatory process, output structure; "none found" per section |
| **deepagents** | System prompt + skills + memory files | `response_format` per sub-agent | Rubric grader treats transcript as untrusted |
| **GPT-Researcher** | `prompts.py` | JSON lists, markdown report | No search operators; inject current date + one prior search |
| **open_deep_research** | `prompts.py` | Pydantic tools | `<Hard Limits>`, `<Scaling Rules>`; topics must be standalone |
| **paper-qa** | `prompts.py` | `{summary, relevance_score}`; `pqac-` keys | "Summarise evidence, don't answer"; quotes in quotation marks; valid-key list |
| **daily_stock_analysis** | Mirrored EN/ZH prompts | Decision dashboard JSON | `one_sentence`, `time_sensitivity`, audience-split advice, `data_limitations[]`, `guardrail_reason` |
| **TrendRadar** | `config/*.txt` | `[{id, tag_id, score}]` omit non-matches | How to read rank timelines; crowd-vs-expert divergence |
| **changedetection.io** | Python | `{important, summary}` | "When uncertain prefer false and explain"; snapshot deliberately excluded from summary |
| **Trading-R1** | `runtime/prompts.py` | Sectioned thesis + `[[[DECISION]]]` | Snippet ≠ evidence until fetched; reported vs projected; cause precedes move |

**Finding.** Two mature prompt-management patterns: **skills as versioned markdown with a drift check** (Anthropic) and **typed contracts whose version is part of the cache key** (ai-hedge-fund). The strongest anti-hallucination device is not a prompt sentence but a **contract the model physically can't break**: cite evidence IDs, code renders numbers (FinRobot, paper-qa, Trading-R1).

---

## 6. Grounding, verification and guardrails

| Repo | Mechanism | Deterministic? | Failure behaviour |
|---|---|---|---|
| **FinRobot V2** | Report-drift (≤1% ok, ≤10% review, else redact); narrative grounding; `publishable/caveated/unpublishable` gate | Yes | Withhold only the dependent field |
| **paper-qa** | Strip citation keys not in context; empty context → refuse without LLM | Yes | Refuse |
| **Trading-R1** | Harness-assigned evidence IDs, lineage, pointer-on-compaction | Yes | — |
| **OpenAI FRA** | Verifier: `unsupported / contradicted / stale_or_unreleased`; revise once | No (LLM checks URLs, a deterministic job) | **Fail closed** |
| **anthropic FS** | Untrusted reader + schema caps; `extract_numbers.py` QC | Partly (`output_schema` stripped at deploy) | — |
| **ai-hedge-fund** | Abstain on LLM/parse failure; fail loud on data | Yes | Abstention excluded from blend |
| **daily_stock_analysis** | Backfill missing fields; clamp score to action band; keep raw + adjusted + reason | Yes | Rule-based fallback |
| **changedetection.io** | Unparseable gate output = important | Yes | **Fail open** (monitoring) |
| **Vibe-Trading** | Prefetched prices are the only citable prices; truncated replies never execute tools | Yes | `token_limit` status |
| **deepagents** | RubricMiddleware grader loop (≤3) | No | `needs_revision` loop |
| **GPT-Researcher / ODR** | Citations prompt-only; LLM renumbers | No | Silent |
| **TradingAgents** | Structured-or-freetext fallback; typed rating authoritative | Partly | One retry |

**Finding.** Ranking of verification strength: **evidence-ID contract + code-rendered numbers** > deterministic substring / number-drift checks > typed LLM verifier with code-side URL/date checks > rubric grader > prompt-only citations. No repo combines all four; that combination is our target.

---

## 7. Memory, learning and state

| Repo | Short-term state | Long-term memory | Learning from outcomes |
|---|---|---|---|
| **TradingAgents** | LangGraph sqlite checkpointer | Markdown decision log (file-locked) | **Settle vs realised alpha after holding window; lessons filtered `resolved ≤ as_of`** |
| **ai-hedge-fund** | Session records | Hash-chained ledger; prompt cache as audit | **Scorecard (hit rate, slugging, rank IC, t-stat) → reweight with floor/cap** |
| **Dexter** | Scratchpad JSONL | Markdown memory + SQLite FTS5 + embeddings; hybrid 0.7/0.3, MMR, 30-day decay; flush before compaction | — |
| **deepagents** | State backend (checkpointed files) | `StoreBackend` namespaced `/memories/` | — |
| **daily_stock_analysis** | DB history | Backtest outcomes | Calibration factor `clamp(acc/conf, 0.5, 1.5)` after ≥30 samples; skill auto-weights |
| **RD-Agent** | Pickled loop per step | `Trace` hist + knowledge base | Hypothesis→experiment→feedback DAG; bandit over actions |
| **TrendRadar** | Per-day SQLite | Rank history, title changes | — |
| **paper-qa** | `PQASession` | tantivy index | — |
| **ODR / GPT-Researcher / OpenAI FRA / ADK** | Graph or session state | None | None |

**Finding.** Only the trading repos **close the loop against outcomes**, and only TradingAgents does it **as-of safely**. Research agents have no outcome memory at all. For fund insights, the decision log + scorecard is the learning mechanism; chat-style memory (Dexter) is a convenience layer.

---

## 8. Evals and metrics

| Repo | Eval harness | Metrics | Look-ahead safety | Weakness |
|---|---|---|---|---|
| **ai-hedge-fund** | Backtest, paper ledger, scorecard | Hit rate, slugging, rank IC, IC t-stat on **excess** return | Clock, blind mode | Single vendor |
| **TradingAgents** | Ticker×date backtest grid; lookahead unit tests | Hit rate, mean alpha per rating; unparseable = unscored | **Strong** (date tests, as-of memory) | 5-day label for multi-month theses |
| **daily_stock_analysis** | Backtest engine; `evals/agent_trajectory` golden samples | Direction accuracy (excl. neutral), win rate, neutral rate | Recency filter | Keyword direction inference |
| **Dexter** | LangSmith, 236-row dataset | **Atomic rubric**: contradiction ⇒ 0, else fraction passed; stratified seeded sampling | None | Final answer only |
| **open_deep_research** | DRB (RACE), LangSmith evaluators | 6 quality dims, **groundedness = grounded claims / total**, completeness, pairwise | None | Cost ~$0.46/task |
| **GPT-Researcher** | **Frozen-input replay** of filter strategies | SimpleQA accuracy, context precision, **pairwise in both orders** | None | — |
| **paper-qa** | LitQA | **Precision (correct/answered) vs accuracy (correct/all)** rewards refusal | None | Data in another repo |
| **Google ADK** | `AgentEvaluator`, 5 runs | `tool_trajectory_avg_score`, `response_match_score ≥ 0.7` | None | Only tests the intro |
| **RD-Agent** | Deterministic factor evaluators + Qlib | IC, ICIR, RankIC, ARR, IR, MDD | Fixed split (p-hacking) | LLM decides SOTA |
| **Vibe-Trading** | Run card | Config/artifact hashes, **training-cutoff overlap warning**, metric citation by hash | Warns | — |
| **Trading-R1 (paper)** | Backtest 63 days, 6 names | CR, Sharpe, HR, MDD | **Window inside training span** | Not credible |
| **deepagents** | `libs/evals` (harbor, clbench) | Scorecard | — | Generic |
| **anthropic FS, OpenAI FRA, FinRobot, TrendRadar, changedetection, zotero** | **None** | — | — | — |

**Finding.** Eval maturity splits cleanly: trading repos measure **outcomes** but not text quality; research repos measure **text quality/groundedness** but not outcomes; vendor templates measure **nothing**. Nobody measures **whether an insight mattered** (lead time, calibrated relevance, PM action) or **cost per kept insight**. A fund-insights harness needs all three layers.

---

## 9. Features, delivery, cost and operations

| Repo | Scheduling | Delivery | HITL | Cost control | Observability / repro | UI |
|---|---|---|---|---|---|---|
| **TradingAgents** | — | Report tree md + HTML | — | quick/deep tiers | Checkpoints, run settings header | CLI |
| **ai-hedge-fund** | Clock | — | Kill switch | **Prompt cache = $0 reruns** | **Hash-chained ledger** | TUI |
| **Vibe-Trading** | Live/paper | 15 chat channels, PDF | — | — | Run card | React + Electron |
| **FinRobot V2** | — | Report | — | — | SQLite artifacts, transcript | Tauri desktop |
| **anthropic FS** | — | Files to `./out` | **Draft-only, human sign-off** | — | — | Claude apps |
| **Dexter** | Cron + active hours + **heartbeat suppression** | WhatsApp | Permission engine | — | Scratchpad JSONL | TUI |
| **OpenAI FRA** | — | Report | — | Host-capped plan | SDK traces | — |
| **deepagents** | — | — | **`interrupt_on` per tool/sub-agent** | Prompt caching (Anthropic only) | Checkpoints | — |
| **daily_stock_analysis** | GH Actions cron, trading-day gate | 14 senders, delivery ledger | — | Per-task token budgets, **no global cap** | Usage HMACs | Web + bots |
| **TrendRadar** | Timeline presets | 9 channels, byte splitter | — | Classified-ledger by prompt hash | — | HTML |
| **changedetection.io** | Per-watch + jitter | **Apprise** (100+ channels) | Preview mode | **Monthly + per-watch cap, `skip_llm` degrade** | Snapshot history | Flask UI |
| **GPT-Researcher** | — | Report | — | `costs.py` per step | — | Next.js |
| **paper-qa** | — | Answer | — | Cost in status line | — | — |

---

## 10. Scorecard (0 = absent, 1 = basic, 2 = solid, 3 = best-in-class; "–" = not applicable)

| Repo | Orch. control | Sub-agent design | Tools | Data / connectors | Prompt contracts | Grounding / verify | Memory / learning | Evals | Metrics | As-of safety | Cost control | Obs. / repro | Safety / HITL | **Total /39** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ai-hedge-fund | 3 | 1 | 0 | 1 | 3 | 2 | 3 | 3 | 3 | 3 | 3 | 3 | 2 | **30** |
| TradingAgents | 2 | 2 | 2 | 2 | 2 | 1 | 3 | 2 | 2 | 3 | 1 | 2 | 1 | **25** |
| daily_stock_analysis | 2 | 2 | 2 | 3 | 2 | 2 | 2 | 2 | 2 | 1 | 1 | 2 | 1 | **24** |
| FinRobot V2 | 3 | 2 | 2 | 2 | 3 | 3 | 1 | 1 | 1 | 1 | 1 | 2 | 2 | **24** |
| Vibe-Trading | 2 | 2 | 2 | 3 | 2 | 2 | 1 | 2 | 2 | 2 | 1 | 2 | 1 | **24** |
| deepagents | 2 | 3 | 3 | 0 | 2 | 1 | 2 | 2 | 1 | 0 | 1 | 2 | 3 | **22** |
| paper-qa | 2 | 1 | 2 | 2 | 3 | 3 | 0 | 3 | 2 | 0 | 2 | 1 | 1 | **22** |
| anthropic FS | 2 | 3 | 2 | 2 | 3 | 2 | 1 | 0 | 0 | 1 | 1 | 1 | 3 | **21** |
| Dexter | 1 | 2 | 3 | 1 | 2 | 1 | 3 | 2 | 1 | 0 | 1 | 2 | 2 | **21** |
| open_deep_research | 2 | 2 | 2 | 2 | 2 | 1 | 0 | 3 | 2 | 0 | 1 | 1 | 1 | **19** |
| RD-Agent | 2 | 1 | 1 | 1 | 2 | 1 | 2 | 2 | 3 | 1 | 0 | 2 | 1 | **19** |
| GPT-Researcher | 2 | 1 | 2 | 2 | 1 | 1 | 0 | 3 | 2 | 0 | 2 | 1 | 1 | **18** |
| OpenAI FRA | 2 | 2 | 1 | 1 | 2 | 2 | 0 | 0 | 0 | 1 | 2 | 2 | 2 | **17** |
| Trading-R1 terminal | 1 | 1 | 2 | 1 | 2 | 3 | 0 | 1 | 1 | 1 | 1 | 2 | 1 | **17** |
| Google ADK | 1 | 1 | 1 | 1 | 2 | 0 | 0 | 1 | 1 | 0 | 0 | 2 | 1 | **11** |
| changedetection.io | 2 | – | 2 | 2 | 2 | 1 | 1 | 0 | 0 | 1 | 3 | 1 | 2 | 17/36 |
| TrendRadar | 2 | – | 2 | 2 | 2 | 0 | 1 | 0 | 1 | 1 | 2 | 1 | 0 | 14/36 |
| zotero-arxiv-daily | 1 | – | 0 | 1 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 4/36 |
| OpenBB | – | – | 3 | 3 | 1 | – | – | – | – | 0 | – | 1 | 2 | data layer |
| edgartools | – | – | 2 | 3 | 2 | – | – | – | – | 2 | – | 1 | – | data layer |
| **ather today** (feature/frontier) | 1 | 2 | 2 | **3** | 1 | 0 | 1 | 1 | 1 | 1 | 1 | 2 | 2 | **18** |
| **ather v2 target** | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 39 |

**How to read it.** The ratings judge the *harness design visible in code*, not the product's popularity or returns. ai-hedge-fund scores highest because its 2026 rewrite made every judgement auditable, cached, clocked and scored, even though its agents are the simplest. ather today is strong on connectors, scheduling and jobs (the platform work of 2026-11-12) and weak exactly where the field's best ideas sit: verification, as-of discipline, a central LLM gateway with cache and budget, and outcome-based evals.

**ather today, justification:**
- *Orchestration 1*: `agents/supervisor.py` is a single `create_agent` ReAct supervisor with delegation tools; flow is LLM-chosen and unbounded beyond the recursion limit.
- *Sub-agents 2*: registry-driven sub-agents (`agents/registry.py`, `agents/sub_agents.py`, 2.2k lines) with per-agent tools and skills, but no trust tiers or structured return contract.
- *Data 3*: P3 connector framework with ~20 types, cursors, DLQ, budgets, capability profiles.
- *Prompt contracts 1*: prompts are seeded markdown (`seed_data/agents/*.md`) with skills, but no typed output contract or versioned cache identity.
- *Grounding 0*: `services/guardrails.py` filters output text for internal artifacts; no claim/evidence checks.
- *Evals 1*: `services/evals.py` replays prompt lists against an agent; no judge, rubric, replay or outcome metrics. MLflow exists for ML models.
- *Cost 1*: `token_credits.py` and per-run cost on schedules; no response cache, no global LLM budget ledger.

---

## 11. Best-in-class per dimension → what ather v2 adopts

| Dimension | Best exemplar(s) | Pattern | ather v2 decision |
|---|---|---|---|
| Orchestration | ai-hedge-fund, FinRobot V2, OpenAI FRA | Code pipeline with LLM steps; caps enforced by host | **Workflow engine** of typed steps; agents only at judgement points |
| Sub-agents | anthropic FS, deepagents | Depth-1, isolated, structured return, trust tiers | **AgentSpec with trust tier** (reader/analyst/writer/operator); deepagents `task` semantics |
| Tools | Dexter, OpenBB, Trading-R1, changedetection | Meta-tools, progressive disclosure, harness-owned IDs/dates, RO/RW flags | **Tool plane** with categories, discovery, RO/RW flags, as-of injection, evidence IDs |
| Data | ather P3, OpenBB TET, edgartools, Vibe-Trading chains | Typed standard models, fall-through on empty, provenance pinning | Keep P3; add **standard models per data family** and **available_at** everywhere |
| Prompts | anthropic FS skills, ai-hedge-fund contracts | Versioned markdown + typed contract in cache key | **Prompt registry**: `prompt_id@version`, schema, eval gate before promote |
| Grounding | FinRobot, paper-qa, OpenAI FRA | Evidence-ID contract, drift check, typed verifier, refusal | **Verification layer** (4 tiers) + publish gate |
| Memory | TradingAgents, ai-hedge-fund, Dexter | Settled decision log, scorecard reweight, hybrid recall | **Decision log + scorecards** (outcomes); deepagents store for chat memory |
| Evals | ODR, GPT-Researcher, Dexter, paper-qa, TradingAgents | Groundedness, frozen replay, rubric, precision-vs-accuracy, lookahead tests | **Eval lab**: 5 levels from unit to forward test, gates in CI |
| Metrics | ai-hedge-fund, RD-Agent, Prophet-Arena-style | IC/t-stat on excess return, Brier, cost | **Metrics catalogue** (§6 of architecture doc) |
| As-of safety | TradingAgents, ai-hedge-fund, Vibe-Trading | Injected clock, as-filed facts, blind mode, cutoff overlap warning | **Clock** object passed to every step and tool; run cards |
| Cost | changedetection.io, ai-hedge-fund | Global + per-source cap with degrade; prompt cache | **LLM gateway** with cache, ledger, `skip_llm` |
| Observability | ai-hedge-fund, Vibe-Trading | Hash chain, run fingerprint | `llm_calls`, run fingerprints, hash-chained `insight_ledger`, MLflow traces |
| Safety / HITL | anthropic FS, deepagents, daily_stock_analysis | Trust tiers, `interrupt_on`, one-way veto | Trust tiers + HITL inbox + risk veto table |

## 12. Anti-patterns seen in code (do not repeat)
- Flow decided by an LLM with no host-side cap (deepagents `recursion_limit=9999`, ADK prompt script).
- LLM decides "is this better than SOTA" (RD-Agent `Replace Best Result`). Code decides.
- Citations that are prompt-only or renumbered by an LLM (GPT-Researcher, ODR); reference list = every URL visited.
- Schema enforcement that is stripped at deploy (anthropic FS `del(.output_schema)`) or never called; validate in our own code path.
- Swallowed failures (`or True` in ODR, `except: return None` in OpenAI FRA, TrendRadar `print` and continue). Fail loud on data, abstain on LLM.
- One model for all roles and a same-family verifier (FinRobot, OpenAI FRA): correlated blindness.
- Personas and debates with no ablation (TradingAgents, ai-hedge-fund personas, FinRobot debate prompts never wired).
- Evals that test only the intro (ADK) or backtests inside the training window (Trading-R1).
- README features that the code no longer has (Dexter planning, FinRobot debate): our docs describe only what is built.
