# OpenBB / Open Data Platform: MCP server and provider abstraction only

## 1. Facts
- **Repo identity:** about 75.4k stars. The GitHub API resolves `OpenBB-finance/OpenBB` to **`openbq-org/OpenBB`** (an org rename/redirect); the clone remote still works.
- **Activity:** last commit 2026-11-13 ("Respect expiration when selecting option strikes", #7808).
- **Licence:** Apache-2.0 for all files (`LICENSE` header: "All files in this repository are licensed under the Apache License, Version 2.0").
- **Language and packaging:** Python monorepo. Meta-package `openbb 5.0.0` (PyPI 2026-09-29), built from `openbb-core>=2.0.1` plus about 20 provider packages and about 15 extension packages.
- **MCP server:** `openbb-mcp-server 2.0.1` depends on `openbb-core`, `fastapi>=0.138.2` and `fastmcp>=4.0.9`.
- **Provider change:** in-tree providers are now only free/public sources (bls, cboe, cftc, deribit, ecb, eia, famafrench, federal_reserve, finra, fred, government_us, imf, jodi, nasdaq, oecd, sec, tmx). **yfinance and fmp are no longer in the monorepo.** They still ship separately on PyPI (`openbb-yfinance 2.1.0`, 2026-11-01; `openbb-fmp 1.6.1`, 2026-05-26, which looks stale).

## 2. Architecture map (the two parts in scope)

### Provider abstraction (`openbb_platform/core/openbb_core/provider/`)
- **`abstract/fetcher.py: Fetcher[Q, R]`** implements the "TET" pattern:
  - `transform_query(params) -> Q` (Pydantic QueryParams)
  - `extract_data(query, credentials)` or `aextract_data` (async wins: `__init_subclass__` aliases it)
  - `transform_data(query, data) -> R | AnnotatedResult[R]`
  - optional `stream_data` for async generators
  - `fetch_data()` chains them. `require_credentials = True` is the default.
- **`standard_models/`** has 181 standard schemas, e.g. `equity_historical.py: EquityHistoricalQueryParams(symbol upper-cased, start_date, end_date)` and `EquityHistoricalData(date, open, high, low, close, volume?, vwap?)`. Providers subclass these and add provider-specific fields.
- **`abstract/provider.py: Provider(name, website, description, credentials, fetcher_dict)`** maps a standard model name to a Fetcher, e.g. `"EquityHistorical": NasdaqEquityHistoricalFetcher`.
- **Registries:** `registry.py` / `registry_map.py` discover installed providers via entry points. `query_executor.py` resolves credentials and runs the fetcher.
- **Routers:** extensions such as `extensions/equity/openbb_equity/price/price_router.py` bind `model="EquityHistorical"` to a route (`obb.equity.price.historical(symbol, provider=...)`). Every installed provider with that model becomes a `provider` choice.
- **Provider coverage for our needs:**
  - Prices: `cboe`, `nasdaq` (EquityHistorical/EtfHistorical/IndexHistorical), `tmx`, plus `openbb-yfinance` if installed.
  - Fundamentals: `sec` (SecBalanceSheet/SecIncomeStatement from XBRL) and `nasdaq`.

### MCP server (`openbb_platform/extensions/mcp_server/openbb_mcp_server/`, about 4.6k LOC)
- **`app/app.py: create_mcp_server(settings, fastapi_app, …)`**
  - It uses `FastMCP.from_fastapi(app, mcp_component_fn=customize_components, route_maps=…)`, so **every REST route of the ODP API becomes an MCP tool automatically**.
  - `customize_components` names each tool from its path (`tool_name_for_route`, e.g. `equity_price_historical`). It tags the tool with its category, compresses and trims the JSON schemas (`compress_schema`, `_trim_model_descriptions`), drops `exclude_args`, and shortens descriptions unless `describe_responses`. It enables a tool only if its category is in `settings.default_tool_categories`, and registers it in a `category_index`.
- **Tool discovery mode** (`enable_tool_discovery`): adds admin tools `available_categories()` and `available_tools(category, subcategory)` plus an `OpenBBToolCatalog` transform. The agent starts with a small tool set and activates more on demand (progressive disclosure to save context).
- **`app/pipeline.py: run_pipeline`** chains tools server-side. Steps have `{id, tool, arguments, inputs:{arg: step_id}}`, so data (e.g. a price history) "never passes through the conversation". It is used to pipe `equity_price_historical` into `technical_rsi` / `quantitative_*`.
- **Other pieces:** `PromptsAsTools` / `ResourcesAsTools` transforms, `ChartArtifactMiddleware`, `auth.py` (Bearer username/password or a FastMCP auth provider), system-prompt file and skills (`skills/` incl. `develop_extension/SKILL.md`), and CLI tools.

## 3. Reusable components

### A. Fetcher TET pattern + standard models
- **What:** typed query in, raw extract, typed rows out. One standard schema serves many providers.
- **Maps to:** **ingest** (our connector framework) and the **event-study price loader**.
- **Adopt:** reimplement the idea. Our connectors probably already have fetch/normalise, so add the explicit `transform_query → extract → transform_data` split and a standard `PriceBar` model so yfinance/Stooq/Tiingo are swappable.
- **Effort:** S.

### B. `run_pipeline` server-side chaining tool
- **What:** a single MCP tool that executes a DAG of other tools and returns only the final step.
- **Maps to:** our **MCP server out** and the analyst chat, e.g. `get_alerts → get_event_window_returns → summarize` without shipping rows through the LLM.
- **Adopt:** reimplement (~120 LOC) on fastapi-mcp. Apache-2.0 also permits copying with attribution.
- **Effort:** S–M.

### C. Category-gated tools and discovery tools
- **What:** `default_tool_categories` plus `available_categories` / `available_tools` for lazy tool loading.
- **Maps to:** our MCP registry exposure to agents (deep-dive, chat).
- **Adopt:** idea.
- **Effort:** S.

### D. Auto-MCP from FastAPI with per-route `mcp_config`
- **What:** each route can carry `name`, `tags`, `enable`, `exclude_args` and `describe_responses`. Schemas are compressed before exposure.
- **Maps to:** the MCP server out. We already use fastapi-mcp, which does the same thing, so copy only the **schema compression and description trimming**, which cuts tool tokens.
- **Effort:** S.

### E. ODP as a sidecar MCP server
- **What:** run `openbb-mcp` in its own container and register it in our MCP registry, so the deep-dive and chat agents get FRED, SEC and prices "for free".
- **Maps to:** the agents only (chat, deep dive). Never the scoring path.
- **Effort:** S. The isolation keeps its heavy dependency tree out of our backend venv.

## 4. Prompt and schema patterns worth copying
- **Tool descriptions:** a brief description by default and full response schemas only on demand (`_extract_brief_description`). Tool descriptions list their associated prompts ("**Associated Prompts:** …").
- **Pipeline tool description** includes a concrete JSON example of a two-step chain. That is a strong pattern for getting agents to use DAG tools correctly.
- **`provider` is an explicit enum argument** on every data tool (`expose_choices`), so the model never guesses sources.

## 5. Pitfalls and anti-patterns
- **Default install no longer includes yfinance/FMP.** Answers and blog posts that show `obb.equity.price.historical("AAPL")` with `provider="yfinance"` require `openbb-yfinance` separately. `openbb-fmp` has not been updated since May 2026.
- **Heavy, fast-moving dependency surface.** It pins fastapi>=0.138 and fastmcp>=4, and pulls in charting/pywry, the CLI and about 35 packages for the meta-package. This risks conflicts with our FastAPI, LangGraph and MLflow stack. Our memory note says the backend venv is container-managed, so adding it there is costly.
- **Indirection:** entry-point discovery, `_key(..., EQUITY_INSTALLED)` conditional registration and generated static assets (`core/openbb/assets/reference.json`). Debugging a bad price means traversing about 4 layers.
- **Credentials:** API keys are configured through `user_settings.json` / env per provider, a second secrets system next to ours.
- **Data provenance:** the free providers (nasdaq/cboe scraping-style endpoints) can break or rate-limit silently. That is fine for chat, but risky for a reproducible event study.

## 6. Licence
Apache-2.0. Copying (e.g. `run_pipeline`, schema compression) is allowed with licence and attribution notices. There is no trademark issue if we do not use the "OpenBB" name.

## Verdict: dependency for event-study prices and fundamentals?
**No, not as a library dependency of the backend.** For the event study we need:
- daily adjusted closes for about 30 tickers and the benchmarks (QQQ/SOXX/SPY) over about 2 years;
- shares outstanding and revenue for a handful of names.

That is roughly 50 lines with `yfinance` directly, or Stooq/Tiingo as a fallback, behind our own `PriceBar` standard model (pattern A). Fundamentals come from **edgartools** (XBRL/companyfacts), which we already plan to add. Cache the price panel in Postgres/parquet and version it with the MLflow run for reproducibility.

**Optional:** run `openbb-mcp-server` + `openbb-yfinance` + `openbb-fred` as an **isolated sidecar MCP** for the analyst chat and deep-dive agents. It costs about 0.5 day, keeps their dependencies out of our venv and never touches scoring. Copy the `run_pipeline` and tool-discovery ideas into our own MCP-out server.
