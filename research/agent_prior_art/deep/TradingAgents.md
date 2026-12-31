# TradingAgents (TauricResearch) — code-level deep dive

## 1. Facts
- **Stars:** ~122k. **Last commit:** 2026-11-04 (`9fa1196`). **Licence:** Apache-2.0 (LICENSE checked). **Language:** Python.
- **Deps:** langgraph>=1.2.12, langgraph-checkpoint-sqlite, langchain-core/openai/anthropic/google-genai, pandas 3, yfinance, stockstats, typer/rich/questionary (CLI), markdown-it-py (HTML report).
- Size: ~28.8k LOC including a large test suite (`tests/test_news_lookahead.py`, `test_tool_date_enforcement.py`, `test_memory_log.py` 1.4k LOC).

## 2. Architecture map
```
cli/main.py → graph/trading_graph.py:TradingAgentsGraph.propagate(ticker, date)
  graph/setup.py:GraphSetup.setup_graph()  (StateGraph(AgentState))
    START ─┬─ <Analyst subgraphs, parallel>  market | social | news | fundamentals   [quick LLM]
           └─ "Memory Log" node (settle past decisions → past_context)
    → Bull ⇄ Bear (graph/conditional_logic.py, count >= 2*max_debate_rounds)        [quick]
    → Research Manager (structured ResearchPlan)                                     [deep]
    → Trader (TraderProposal)                                                        [quick]
    → Aggressive → Conservative → Neutral (count >= 3*max_risk_rounds)               [quick]
    → Portfolio Manager (structured PortfolioDecision)                               [deep] → END
  agents/tools.py   LangChain tools; trade_date injected via InjectedState, clamped by date_window.as_of
  dataflows/router.py:route_to_vendor  explicit vendor chain with typed errors
  dataflows/vendors/*  yahoo, alpha_vantage, sec_edgar, fred, reddit, stocktwits, polymarket
  memory/log.py (append-only markdown log) + settlement.py + reflection.py
  backtest.py (ticker×date grid) · reporting.py / report_html.py (report tree)
  graph/checkpointer.py (sqlite checkpoint, resume)
```
Model tiers: `default_config.py` keys `quick_think_llm` / `deep_think_llm` (env `TRADINGAGENTS_QUICK_THINK_LLM` etc.). Only Research Manager and Portfolio Manager use the deep tier; every analyst, debater, the Trader and the Reflector use the quick tier.

## 3. Components worth reusing

### 3.1 Analyst-as-subgraph with bounded tool rounds
- **Path:** `tradingagents/graph/setup.py:_analyst_graph`.
- **How:** each analyst is compiled as its own `StateGraph(AgentState, output_schema=TypedDict({report_key: str}))`. Its messages stay private, and only its report key reaches the parent graph, so parallel analysts never write the same key. Routing is `agent → tools → agent` until `rounds(messages) >= max_tool_rounds` (default 20). After that a `wrap_up` node appends a fixed "write your report now" HumanMessage, and that turn ends the subgraph whatever the model answers. This prevents recursion-limit crashes.
- **Also:** the full `path_map` dicts (`DEBATE_PATH_MAP`, `RISK_ANALYSIS_PATH_MAP`) are shared by every conditional edge, so a router fall-through cannot hit a missing key (#1088).
- **Maps to:** deep-dive agent and digest agents (LangGraph sub-agents); register agent.
- **Adopt:** copy the pattern (Apache-2.0, keep the NOTICE). **Effort: S.**

### 3.2 Decision log, settlement against realised alpha, point-in-time lessons
- **Paths:** `memory/log.py:TradingMemoryLog`, `memory/settlement.py:fetch_returns/settle_pending`, `memory/reflection.py:Reflector`.
- **How:**
  - `store_decision` appends `[date | ticker | rating | pending]` + DECISION to a markdown file, separated by `<!-- ENTRY_END -->`. That delimiter is chosen because LLM prose cannot emit it. The write is idempotent per (ticker, date) and file-locked.
  - On the next run, a "Memory Log" node runs in parallel with the analysts and settles pending entries. It enters at the **first close after the trade date** (#1518: news is read after that day's close) and exits `holding_period_days` (default 5) sessions later. Alpha = raw minus the benchmark, which is picked by exchange suffix (`benchmark_map`, SPY by default). The benchmark is valued with `.asof()` so calendars can differ.
  - Settlement refuses partial windows and leaves them pending. It drops today's live bar. It records `resolution_date` = the last bar used.
  - The Reflector (quick LLM) writes 2–4 sentences: what the N-day alpha shows, which part of the thesis it supports, and one lesson. The prompt explicitly warns that a short window may not judge a long thesis.
  - `get_past_context(ticker, n_same=5, n_cross=3, as_of=…)` keeps only entries with `resolved <= as_of`, so a backtest never learns from outcomes that had not happened yet (#1251). The result is the full text for same-ticker entries plus reflection-only text for cross-ticker entries. Only the Portfolio Manager reads it.
  - A separate `.settle` lock means two concurrent runs never pay for the same reflection twice.
- **Maps to:** score stage. Our scored alerts become "decisions": settle each alert's relevance or alpha label after a horizon, store the resolution date, and feed lessons to the digest agent with an as-of filter. This is also the label source for our logistic score.
- **Adopt:** reimplement in Postgres (an `alert_outcome` table with `resolved_at`) and keep the as-of filter semantics. **Effort: M.**

### 3.3 As-filed EDGAR fundamentals (restatement-safe)
- **Path:** `dataflows/vendors/sec_edgar.py:_as_of` and `_statement`.
- **How:** reads companyfacts JSON. For each `(period_end, span)` it keeps the fact with the latest `filed <= as_of_date`, so an amendment counts only from the day it was filed. The docstring example: Apple 2008 total assets read 39.6B until the 2010 amendment restated them to 36.2B.
  - Tags are tried in order and never summed, because filers renamed lines over the years.
  - Duration facts must match a span. A YTD-only 10-Q cash flow is not differenced into a quarter.
  - The SEC User-Agent is required. Responses are cached per CIK.
```python
if fact["filed"] > as_of_date or index is None or key in values:
    continue
...
if seen is None or fact["filed"] >= seen["filed"]:
    latest[key] = fact
```
- **Maps to:** ingest (EDGAR connector) and the verify date check.
- **Adopt:** copy `_as_of` almost verbatim. **Effort: S.**

### 3.4 Point-in-time guard for every dated tool (the "date-leak fix")
- **Paths:** `dataflows/date_window.py`, `agents/tools.py`.
- **How:**
  - Tools take `trade_date: Annotated[str, InjectedState("trade_date")]`, and `as_of(requested, trade_date)` clamps any model-supplied date to at most the run date. It also canonicalises the date, because `"2026-7-3"` sorts after `"2026-07-23"` as text.
  - `in_window` uses half-open `[start, end+1d)` in UTC. An **undated item is kept only if the window reaches the present.**
  - `coverage_gap()` returns an explicit "`<source> unavailable for a..b: it only serves recent items, so this is not an absence of X>`" placeholder rather than an empty list. This avoids false "no news" claims.
  - `withhold_live_profile` blocks present-day snapshots in historical runs.
- **Maps to:** ingest/triage (an as-of-correct replay for our eval), and the verify date checks.
- **Adopt:** copy `date_window.py` (about 170 LOC). The coverage-gap placeholder is directly useful in digest prompts. **Effort: S.**

### 3.5 Vendor router with typed errors
- **Path:** `dataflows/router.py:route_to_vendor`.
- **How:** the configured comma list *is* the chain, with no silent fallback to vendors the user did not choose (#988). The router distinguishes `VendorUnavailableError` (try the next vendor), `VendorNotConfiguredError` (skip it, but surface it if all fail) and `NoMarketDataError` (try the next vendor, and report "no data" as distinct from "outage").
- **Maps to:** our connector framework's error taxonomy. **Adopt:** reimplement the idea. **Effort: S.**

### 3.6 Structured-or-freetext fallback
- **Path:** `agents/structured.py`.
- **How:** `bind_structured` tries `with_structured_output` and returns None if the provider lacks it. `invoke_structured` treats a `None` parse (a thinking model answered in prose) as a miss, then makes one free-text retry. The `NO_EXTERNAL_TOOLS` prompt suffix stops the model from calling a non-existent search tool while it is bound to the schema. The PM's typed `rating` is authoritative and is never re-parsed from the text, because a rating quoted inside the thesis could overwrite it.
- **Maps to:** the extract stage. **Effort: S.**

### 3.7 Backtest grid
- **Path:** `backtest.py:run_backtest/summarize`.
- **How:** a ticker×date grid built by `iter_grid`, which stops at today. Each run uses its own memory log (`results_dir/backtest/<run_id>/trading_memory.md`) so a sweep does not pollute live context. Cells already logged are skipped, so the sweep resumes. A final settle pass covers every ticker. `summarize` reports hit rate (sign of alpha × rating direction) and mean alpha per rating, and counts unparseable ratings as "unscored" rather than as misses. The module states that it is not a portfolio simulator.
- **Maps to:** our as-of eval harness (score vs baselines). **Effort: S–M.**

### 3.8 Report generation
- **Paths:** `reporting.py:write_report_tree`, `report_html.py:render_report`.
- **How:** writes one folder per stage with a markdown file per agent, plus `complete_report.md` (with a header listing the run settings and vendor chain) and a self-contained HTML version (markdown-it). On re-run it removes only files it owns.
- **Maps to:** digests. **Effort: S.**

## 4. Prompt and schema patterns worth copying
- **Pydantic field descriptions as output instructions** (`agents/schemas.py:PortfolioDecision`). Field `rating` says to "commit to the stronger side… choose Hold only when evidence is still balanced". This is the anti-fence-sitting rule we want for alert severity.
- **Reflection prompt:** a fixed 3-part structure (cite the figure, then the thesis part supported or undercut, then one lesson), 2–4 sentences of plain prose, "stored verbatim… every word must earn its place".
- **Lessons injection:** an optional `lessons_line` that appears only when past context exists, with the instruction "If prior lessons are referenced… incorporate them; otherwise rely solely on the current analysis".
- **Social post screening** (`agents/post_screen.py`): each post gets two typed questions ("about the instrument?" true/false, and stance bullish/bearish/neutral) with calibrated probabilities. A post is dropped only when P(about) < 0.3, and a stance counts only when its confidence is ≥ 0.5. The uncertain middle is kept. This is a good cheap-triage pattern for X posts about a lab.

## 5. Pitfalls and anti-patterns
- Bull/bear and risk debates are free-text role-play on the quick model, so cost scales with rounds, while the evidence grounding sits only in the analyst reports. There is no quote-level verification.
- The memory log is a markdown file parsed with regex. It works for a single user but needs file locks and does not scale. Use a DB.
- A 5-day alpha window is used to label theses written for months. They mitigate this only in the prompt.
- The default vendor chain is yfinance, which is unreliable and rate-limited (there is a dedicated rate-limit test). Settlement fetches prices live on every run.
- Turn routing uses `startswith("Bull")` on speaker labels, which is fragile under i18n. They patched over this with full path maps.

## 6. Licence
Apache-2.0. Copying into a public MIT/Apache repo is fine with attribution and a carried NOTICE or licence header. The modules with the strongest case for verbatim copying are `sec_edgar._as_of`, `date_window.py` and `settlement.fetch_returns`.
