# edgartools (dgunning/edgartools): code-level deep dive

## 1. Facts
- **Stars, activity, version:** about 2.85k stars. Last commit 2026-11-13 (very active, daily). Version `6.1.0` (`edgar/__about__.py`).
- **Licence and language:** MIT (`LICENSE.txt`, © Dwight Gunning). Python ≥3.11.
- **Runtime deps** (`pyproject.toml`): httpx2 (Pydantic's httpx fork), pandas≥2.2.2, pyarrow, lxml≥6.1.3, pydantic≥2.4, rich, stamina (retry), pyrate-limiter≥4, httpxthrottlecache[httpx2]≥0.6.1, rank_bm25, rapidfuzz, orjson, jinja2, truststore.
- **Footprint:** heavy-ish, but pure Python with no native toolchains beyond lxml/pyarrow.
- **Uptake:** FinRobot V2 depends on it (`edgartools>=5.31.5`), which is a signal of adoption.

## 2. Architecture map
- **HTTP layer** (`edgar/httpclient.py`):
  - A global `HTTP_MGR = get_http_mgr(request_per_sec_limit=get_edgar_rate_limit_per_sec())`.
  - The default is **9 req/s**, set by env `EDGAR_RATE_LIMIT_PER_SEC`. `_create_rate_limiter` builds a blocking `pyrate_limiter.Limiter(InMemoryBucket([Rate(n, SECOND)]))`. `_validate_rate_limit` rejects values <1, because pyrate only asserts.
  - An HTTP cache (httpxthrottlecache) uses per-host regex rules (`_get_cache_rules`): `/submissions` and `/api/xbrl/companyfacts` are cached for 30 s, and the daily index for 30 min.
  - User-Agent comes from `user_agent_factory=get_identity`.
- **Identity** (`edgar/settings.py`):
  - `set_identity("Name email")` writes env `EDGAR_IDENTITY` and closes the clients.
  - `get_identity()` reads the env. **If it is missing, it calls `ask_for_identity()`**, which runs a Rich `Prompt.ask` with a 60 s `threading.Timer(interrupt_main)`.
- **Filings index / objects** (`edgar/_filings.py`):
  - `get_filings(year, quarter, form=…)` uses the quarterly/daily index.
  - `Filing.obj()` dispatches by form to a typed object: 8-K→`CurrentReport`, S-1→`RegistrationS1`, 4→`Form4`, D→`FormD`, and so on.
- **Live feed** (`edgar/current_filings.py`):
  - `get_current_filings(form, owner, page_size)` and `iter_current_filings_pages` scrape the `browse-edgar?action=getcurrent&output=atom` feed. It covers about 24 h and refreshes every few minutes.
  - `parse_title` uses the regex on `"144 - monday.com Ltd. (0001845338) (Subject)"`. `parse_summary` extracts `Filed:`/`AccNo:`.
- **8-K** (`company_reports/current_report.py: CurrentReport`):
  - `items` unions two strategies: section-tree parse (only kept if items contain a dot) and regex over the primary-doc text.
  - The regex pieces are `_ITEM_ANCHOR` (start of line or a ≥5-char rule line), `_ITEM_LABEL = r'Item\s*[-–—:]?\s*'` and `_ITEM_NUMBER = r'[1-9](?:\s*\.\s*\d{1,2})?(?!\d)'`. This avoids false hits like "Item 2024 awards" and "Item 401(k)".
  - Also: `__getitem__("2.02")`, the item title table (`"ITEM 1.01"…`), `press_releases`, `get_exhibit`, `has_earnings`/`earnings`, `date_of_report`, and `to_context(detail)`, which produces LLM-ready text.
- **S-1** (`offerings/prospectus/`):
  - `registration_s1.py: RegistrationS1.from_filing` provides `cover_page: S1CoverPage`, `offering_type: S1OfferingType` (IPO/SPAC/Resale/Debt/Follow-On, from `_s1_classifier.py`), `fee_table`, `total_offering`, `selling_stockholders`, `dilution`, `capitalization`, `underwriting`, `takedowns`, `related_filings`, and `section('risk_factors')` (via `_sections.py`).
  - **`drs.py`** handles DRS/DRS-A confidential drafts and detects the underlying form from the cover text.
  - `lifecycle.py` links DRS → S-1 → S-1/A → 424B.
- **Form D** (`offerings/exempt/formd.py: FormD`): private raises, with `is_new` and `to_context`. This is relevant for private labs (Anthropic, xAI, Mistral-US entities) until any IPO.
- **Form 4** (`ownership/forms.py: Ownership`): `market_trades`, the acquired/disposed split, `non_derivative_table`, `to_dataframe(detailed, include_metadata)` and `summary.py`.
- **XBRL** (`edgar/xbrl/`): `xbrl.py`, `statements.py`, `statement_resolver.py`, `standardization/`, `stitching/` (multi-period). `Company.get_financials()` and `Company.get_facts()` read companyfacts (`entity/core.py`).
- **Ticker↔CIK** (`reference/tickers.py`, `entity/tickers.py`): `find_cik`, `find_ticker`, `get_company_tickers`, `get_ticker_from_cusip`. It bundles `company_tickers.parquet` in the package and refreshes from sec.gov `company_tickers.json` (cached 30 s).
- **MCP server** (`edgar/ai/mcp/server.py`, `tools/*.py`):
  - A `@tool(name, description, params, required)` decorator in `tools/base.py` builds `Tool(**kwargs)`, and responses are wrapped in `ToolResponse`.
  - Tools: `edgar_company`, `edgar_search`, `edgar_filing`, `edgar_read`, `edgar_monitor` (live feed, form filter, limit ≤100), `edgar_ownership` (insiders / fund_portfolio / portfolio_diff, days=90, ≤25 trades per Form 4), `edgar_text_search` (EFTS full-text), `edgar_compare`, `edgar_trends`, `edgar_screen`, `edgar_notes`, `edgar_proxy`, `edgar_fund`. There are also prompts.

## 3. Reusable components

### A. Live filings poller (`get_current_filings`)
- **Mechanics:** Poll the Atom feed by form, every 2–5 min, for `8-K`, `S-1`, `DRS`, `4`, `D`, `SC 13D`. Dedup on accession number.
- **Maps to:** ingest (EDGAR connector).
- **Adopt:** dependency.
- **Effort:** S.

### B. 8-K item extraction (`CurrentReport.items`, `['1.01']`)
- **Mechanics:** Item codes become structured features: 1.01 material agreement, 2.02 results, 2.03 obligations, 5.02 officer change, 7.01/8.01 Reg FD and other events.
- **Maps to:** triage (skip the LLM for 9.01-only filings), extract (feed only the relevant item text plus EX-99 press releases), and score (an `item_code` feature).
- **Adopt:** dependency.
- **Effort:** S.

### C. S-1 / DRS / lifecycle objects
- **Mechanics:** Typed cover page, offering type, sections (risk factors), dilution and capitalization tables, and DRS→S-1 linking.
- **Maps to:** extract for the Anthropic or other lab IPO scenario. Feed `section('risk_factors')`, MD&A and use of proceeds to the strong LLM with verbatim quoting.
- **Adopt:** dependency.
- **Effort:** S–M. S-1 parsing of a novel filer is the least battle-tested area, so add fixtures.

### D. Form 4 tables
- **Mechanics:** `Ownership.market_trades` with the A/D split → net insider selling per ticker over a window.
- **Maps to:** a score feature or context for neocloud/semis tickers.
- **Adopt:** dependency.
- **Effort:** S.

### E. Ticker/CIK resolution
- **Mechanics:** `find_cik(ticker)` and `find_ticker(cik)` with a bundled parquet.
- **Maps to:** the register (exposure map lab→ticker, entity resolution of filers).
- **Adopt:** dependency.
- **Effort:** S.

### F. XBRL statements / companyfacts
- **Mechanics:** `Company(t).get_financials().income_statement()` and `get_facts()`.
- **Maps to:** event-study context (revenue scale for "material" thresholds) and deep-dive numbers labelled `computed`.
- **Adopt:** dependency.
- **Effort:** S.

### G. MCP tools
- **Maps to:** the analyst chat and deep-dive agent, which could mount `python -m edgar.ai.mcp` as an external MCP server in our MCP registry.
- **Adopt:** dependency via our registry. Prefer our own thin tools for the pipeline (deterministic), and expose edgartools MCP only to agents.
- **Effort:** S.

### H. Rate-limit + cache pattern
- **Mechanics:** pyrate-limiter + per-host cache TTLs.
- **Maps to:** our connector framework's per-source throttle.
- **Adopt:** idea (we have our own).
- **Effort:** S.

## 4. Prompt and schema patterns worth copying
- **`to_context(detail='minimal'|'standard'|'full')`** on report objects (CurrentReport, FormD, …) produces compact LLM-ready text with tiered verbosity. Mirror this on our `Insight`/story objects for agent context budgets.
- **MCP tool descriptions** use the format "Use this to …" + `Examples:` + enum-typed `analysis_type`. Each response states truncation explicitly (`transaction_total`, `transactions_truncated`). Copy this for our MCP-out server.

## 5. Pitfalls and anti-patterns
- **Interactive identity prompt.** `get_identity()` → `ask_for_identity()` blocks for up to 60 s and then calls `interrupt_main`. In a Procrastinate worker, **always set `EDGAR_IDENTITY` in env** (or call `set_identity` at worker boot), or a job can hang or interrupt.
- **Process-global sync HTTP client and limiter.** `HTTP_MGR` is module-global and the in-memory bucket is per process. With N workers we get N×9 req/s. Set `EDGAR_RATE_LIMIT_PER_SEC` to about 9/N, or route all EDGAR calls through one queue. The library is sync, so wrap it in `asyncio.to_thread` from async code.
- **Feed coverage.** The live feed covers about 24 h only. After downtime, backfill with `get_filings(…)` or the daily index, plus `Company(cik).get_filings(form=…)`, keyed on accession number.
- **Frequent breaking churn.** Major versions move fast (5.x → 6.1 in months; the pandas-3 work is pending for 7.0), so pin `edgartools~=6.1`. It also writes a cache and local data dir (`EDGAR_LOCAL_DATA_DIR`), so point that at a container volume.
- **Heuristic parsing.** 8-K item detection is heuristic (there are documented 95% figures and issue-number comments). Always also read the SEC header item list (`items` metadata in submissions JSON) when available, and treat a disagreement as a flag.
- **Private labs.** Anthropic, OpenAI and other private labs have no 10-K/10-Q. Before any S-1 or DRS, their EDGAR footprint is Form D. Neocloud tickers (CoreWeave, Nebius and the like) are the 8-K/Form 4 targets.

## 6. Licence and dependency verdict
MIT, fully compatible. **Recommendation: use it as a dependency** (pinned) for the EDGAR connector. It gives us the feed, 8-K items, S-1/DRS, Form 4, Form D, XBRL, ticker/CIK and an MCP server, which is weeks of work replaced by about 1 day of integration. Wrap it behind our connector interface:
- Normalise to our `RawDoc` (accession, form, cik, filed_at, items, url, text by item).
- Keep the identity, rate-limit and cache env set per worker.
- Store accession numbers for idempotency.

Fallback: if pinning or perf becomes painful, the raw endpoints are simple enough to replace selectively: the Atom feed, `data.sec.gov/submissions/CIK##########.json` and `companyfacts`.
