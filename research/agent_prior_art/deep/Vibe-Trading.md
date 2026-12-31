# Vibe-Trading (HKUDS) — code-level deep dive

## 1. Facts
- **Stars:** ~38k. **Last commit:** 2026-11-12 (`0025531`). **Licence:** MIT (LICENSE, © 2026 Vibe-Trading Contributors), plus a NOTICE file. The NOTICE covers bundled Qlib factor definitions (Apache-2.0) and OFL fonts. **Languages:** Python backend (`agent/`) and a React/Vite frontend, with an Electron desktop app.
- **Deps:** langchain 1.x, langgraph 1.2, fastapi/uvicorn/sse-starlette, **fastmcp 3.x (<4)**, mcp>=1.30, pandas<3, duckdb, scikit-learn, yfinance, akshare, tushare, ccxt, weasyprint+reportlab (PDF), ddgs (web search), jinja2, mistune+nh3 (sanitised markdown).
- **Size:** about 2.4k source files. It is a large product: research agent, swarm, backtest engine, paper and live brokers, 15+ chat channels, and an alpha zoo.

## 2. Architecture map
```
agent/api_server.py (FastAPI) · agent/cli · agent/mcp_server.py (FastMCP, 81 tools)
agent/src/agent/loop.py         single ReAct agent (context budget, compaction, tool lifecycle)
agent/src/swarm/
  presets/*.yaml (30 teams)     agents[{id, role, system_prompt, tools, skills, max_iterations, timeout}] + tasks DAG
  presets.py                    load/validate preset, topological layers preview
  task_store.py                 validate_dag, topological_layers
  runtime.py:SwarmRuntime       layer-by-layer execution; parallel within a layer (ThreadPoolExecutor), retries, cancel, resume
  worker.py                     per-agent ReAct loop: finish_reason handling, content-filter, artifacts
  context.py:WorkerContext      token budgeting; offloads old tool results to files and leaves a receipt
  grounding.py                  prefetches real OHLCV for symbols found in user_vars
agent/src/providers/chat.py     LangChain wrapper: streaming, finish_reason normalisation
agent/backtest/
  runner.py                     runs generated signal_engine.py in a sandbox; calls validate_signal_timing
  signal_timing.py              AST check for shifted targets
  run_card.py                   "Trust Layer" run card (JSON + MD)
  loaders/registry.py           FALLBACK_CHAINS per market, resolve_loader
agent/src/factors/base.py       operator lookahead bans (delta d>=1)
```

## 3. Components worth reusing

### 3.1 Swarm presets as YAML DAGs
- **Paths:** `agent/src/swarm/presets/*.yaml` (e.g. `investment_committee.yaml`), `presets.py`, `runtime.py`.
- **How:**
  - Each preset declares `agents` (role, a long system_prompt with `{target}`/`{market}` vars, a tool allow-list, skills, `max_iterations: 50`, `timeout_seconds: 1800`, `max_retries: 1`) and `tasks` with `depends_on` and `input_from: {bull_report: task-bull}`.
  - The runtime computes `topological_layers`, runs each layer in parallel and the layers serially, and injects upstream task summaries under named keys.
  - Example flow: bull ∥ bear → risk officer → PM. There are 30 presets: earnings desk, event-driven, geopolitical war room, sentiment, and others.
- **Maps to:** digests and the deep-dive agent. A "lab deep-dive" preset could run research ∥ talent-moves ∥ filings → synthesiser → PM brief. We would implement it with LangGraph Send/fan-out instead of their threadpool runtime.
- **Adopt:** reimplement the preset *schema* (YAML → LangGraph builder). **Effort: M.**

### 3.2 Market-data grounding prefetch
- **Path:** `src/swarm/grounding.py`.
- **How:** regex-scan the user variables for suffixed symbols (`NVDA.US`, `700.HK`, `BTC-USDT`). Bare 2–5 letter caps tokens are promoted to `.US` after passing through a stopword list (ETF, CEO, GDP…). Then fetch the last N days of OHLCV via `resolve_loader("auto")`, swallowing failures per symbol, and splice in a markdown block. Workers are told these are **the only prices they may cite**. The stated rationale: LLMs "cheerfully quote prices from their training data".
- **Maps to:** digests and the deep dive. Prefetch ticker prices and exposure-map facts before the agent writes, and forbid uncited numbers. **Effort: S.**

### 3.3 Run card with training-window overlap warning
- **Path:** `agent/backtest/run_card.py:write_run_card, _model_provenance, _metric_citations`.
- **How:**
  - Writes `run_card.json` + `run_card.md` containing: a config hash, a strategy-file hash, data sources, scalar metrics, artifacts with sha256, hashed tool traces, and model provenance (provider/model_id per generated file).
  - **Training overlap:** if `model_training_cutoff` is missing or invalid, it warns "assume results may reflect what the model remembers". If the backtest `end_date < cutoff`, it warns that the window ends before the training cutoff for that model.
  - Signal-timing metadata is recorded (`engine_delay_bars: 1`).
  - `_metric_citations` cites a metric only if its value **exactly equals** (Decimal compare) the cell in a single-row `artifacts/metrics.csv` whose sha256 matches the manifest. Symlinks and paths outside the run dir are rejected.
- **Maps to:** score eval and verify. Every as-of eval run of ours should emit a card naming the triage/extract/judge models, their cutoffs and the eval window, and flag overlap (for example, a frontier-lab event from before the model cutoff could be memorised). The Decimal-exact metric citation maps onto our "verbatim evidence" check.
- **Adopt:** copy the provenance and warning logic (MIT). **Effort: S.**

### 3.4 Signal-timing guard (rejects target shifts)
- **Paths:** `agent/backtest/signal_timing.py:output_delays, validate_signal_timing`. It is called in `backtest/runner.py:1526` before generated code runs.
- **How:** an AST walk over `SignalEngine.generate` that tracks shift offsets through assignments, `.shift(n)`, `x[i-n]`, `.iloc[:-n]`, preserving methods (`fillna`, `ffill`, `clip`…), and if/for branches.
  - If **returned** targets carry a positive shift ≠ `intentional_signal_delay_bars`, it raises `signal_timing_double_delay`, because the engine already executes close-of-bar targets at the next open.
  - Note: this guards against *double delay*, not look-ahead. The actual look-ahead bans are elsewhere: `src/factors/base.py` (`delta` requires `d >= 1`) and `quantlib/impact.py` ("a negative shift is look-ahead bias").
- **Maps to:** verify. The lesson for us is static checks on LLM-written code before executing it. Our system does not generate strategy code, so this is low priority. **Effort: S (idea).**

### 3.5 Truncated-reply handling
- **Paths:** `src/swarm/worker.py:~1082`, `src/providers/chat.py:_dedupe_finish_reason` and the streaming path around line 592.
- **How:**
  - If `finish_reason ∈ {length, max_tokens, max_output_tokens}`, the worker returns `status="token_limit"` with an explicit error. It **does not execute any tool calls from that response** and does not treat an existing report file as a deliverable.
  - OpenRouter emits a finish_reason per chunk, so the concatenated `"stopstop"` is normalised by suffix.
  - A stream that ends **without** a terminal finish_reason raises `ConnectionError` instead of defaulting to "stop", because LangChain would otherwise release a truncated report.
  - Content-filter finishes get their own counter and a skip message.
- **Maps to:** extract and digests (we use OpenRouter). This is directly applicable: a truncated `Insight` JSON must count as a failure or abstention, never as a partial success. **Adopt:** copy the logic. **Effort: S.**

### 3.6 Data-source fallback chain
- **Path:** `agent/backtest/loaders/registry.py`.
- **How:**
  - `FALLBACK_CHAINS[market]` is an ordered list sorted by IP-ban risk first, then quality (us_equity: yahoo → stooq → sina → eastmoney → yfinance → tiingo → fmp → finnhub → alphavantage → …).
  - `resolve_loader` walks the chain. A constructor exception (missing token) is treated as unavailable.
  - Explicit sources in `_NO_NETWORK_FALLBACK_SOURCES` (local, fmp, nobitex…) **never silently degrade**: the caller asked for that provenance. Toman vs USDT is cited as a six-orders-of-magnitude caliber error.
  - The order can be overridden by environment (`MARKET_DATA_ORDER_<MARKET>`), applied in place.
  - `mixed_caliber_warning` flags mixing adjusted and unadjusted price series.
- **Maps to:** ingest connectors. Our connectors should have a per-source-class chain plus a "provenance-pinned" flag. **Effort: S.**

### 3.7 MCP server
- **Path:** `agent/mcp_server.py` (FastMCP, about 3.4k LOC, 81 tools).
- **How:**
  - Every tool returns a JSON envelope: `_json_ok(**payload)` or `_json_error(error, error_type)`.
  - A `_ToolPolicyMiddleware` filters by deny-prefix in both `on_list_tools` and `on_call_tool`.
  - Shell tools are **off by default** (fail-closed, with CVE references).
  - For HTTP/SSE transports, Host and Origin allow-list middleware (loopback by default) protects against DNS rebinding. A missing Origin is allowed for non-browser clients.
  - Data tools bound their payloads with `cap_rows`: even-stride sampling with the last bar pinned, returning `{rows, returned, truncated: true, policy}`.
  - No order-placing tool is exposed.
- **Maps to:** MCP server out. Copy the envelope, the deny-prefix middleware, the host guard and the cap_rows idea into our fastapi-mcp layer. **Effort: S.**

### 3.8 Worker context offload
- **Path:** `src/swarm/context.py:WorkerContext.compact`.
- **How:** under token pressure, old tool results (only those already seen by at least one model call, and at least `TOOL_RESULT_LIMIT/10` long) are redacted, saved to files, and replaced by a receipt: "returned earlier, not missing… use read_file… do not refetch".
- **Maps to:** the deep-dive and chat agents. **Effort: M.**

## 4. Prompt and schema patterns worth copying
- **Preset agent prompts:** role, then mission, then `## Task` with vars, then `## Analytical dimensions` (subsections naming `load_skill(...)`), then a numbered `## Required outputs`. Each bull point carries a confidence level (high/medium) and there is an explicit "main risk to the bull case" section.
- **Anti-hallucination guards in prompts:** the bear prompt says "there is no DCF engine here, so do NOT report a DCF intrinsic value; anchor on something you can source… with the assumption labelled". This is a good model for "don't claim capabilities you lack".
- **Task schema:** `{id, agent_id, prompt_template, depends_on[], input_from{key: task_id}}` plus `variables[{name, description, required}]`.

## 5. Pitfalls and anti-patterns
- The scope is huge (brokers, 15 chat channels, a pixel office). Most of it is irrelevant to us and shows heavy security-patch churn (multiple GHSAs on bash/MCP). Do not vendor whole modules.
- Swarm workers are given `bash` and `write_file` and run for up to 50 iterations / 30 minutes each. That is costly and risky. Our budget forbids it.
- The swarm runtime uses threads and daemon threads with custom resume overlays. It reimplements what a LangGraph checkpointer provides.
- Grounding relies on regex ticker detection with stopword lists, which is brittle. We have an explicit exposure map instead.
- The signal-timing check is a "bounded source check, not a proof". Generated code still runs, though under a sandbox.

## 6. Licence
MIT, so copying is fine with the copyright notice. Exceptions: the files under `factors/zoo/qlib158` are Apache-2.0 (Qlib), and the zoo formulas carry their own LICENSE.md. Those are not relevant to us.
