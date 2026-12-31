# gpt-researcher: code-level deep dive (2026-11-13)

## 1. Facts
- **Repo:** assafelovic/gpt-researcher. About 30.7k stars. Last commit 2026-11-09 (it removed the AWS ECR/Terraform workflows). Pushed 2026-11-12.
- **Licence:** Apache-2.0 (LICENSE file checked).
- **Language:** Python. There is a Next.js frontend in `frontend/`.
- **Main dependencies:** langchain(-community), tiktoken, json_repair, aiohttp, bs4, arxiv, duckduckgo-search, fastapi, mcp/langchain-mcp-adapters, and an optional `ag2` for `multi_agents/`.
- **Size:** `gpt_researcher/` is about 8.7k lines in the core. `multi_agents/` is a separate LangGraph editor/reviewer/fact-checker team. `deep_agents/` is a newer deepagents port with Deep Research Bench (DRB) harness files.

## 2. Architecture map
```
GPTResearcher (agent.py)
 ├─ choose_agent()              actions/agent_creator.py   LLM picks a persona and role prompt
 ├─ ResearchConductor            skills/researcher.py
 │   ├─ plan_research → plan_research_outline → generate_sub_queries   actions/query_processing.py
 │   ├─ per sub-query: _process_sub_query
 │   │    ├─ _scrape_data_by_urls → retrievers (retrievers/*) → scraper (scraper/*)
 │   │    ├─ MCP path: retrievers/mcp/retriever.py → mcp/tool_selector.py → mcp/research.py
 │   │    └─ context_manager.get_similar_content_by_query → context/select.py
 │   └─ SourceCurator.curate_sources (optional)       skills/curator.py
 ├─ ReportGenerator              skills/writer.py → actions/report_generation.py → prompts.py
 ├─ DeepResearchSkill            skills/deep_research.py   (breadth×depth recursion)
 └─ costs                        utils/costs.py; agent.add_costs() via cost_callback
```
Control flow:
1. Pick a persona.
2. Run one search on the raw query to give the planner context.
3. The strategic LLM writes N sub-queries.
4. Each sub-query runs concurrently: search, then scrape, then select chunks.
5. The selected chunks are concatenated into one context string.
6. The context goes to one large report prompt.

There is no persisted state. `visited_urls` is an in-memory set that is shared with child researchers so URLs are not fetched twice.

## 3. Components worth reusing

### A. Context filter with a relative-threshold BM25 (`context/lexical.py`, `context/select.py`)
- **What it is.** A chunk selector with no API calls.
  - Pages are split with `RecursiveCharacterTextSplitter(1000, 100)`.
  - Chunks are scored with a self-contained BM25: k1=1.5, b=0.75, IDF computed from the passages themselves, a light plural stemmer and a stopword list.
  - A chunk is kept if `score >= 0.5 * best`, up to 25 chunks (`KEYWORD_RELATIVE_THRESHOLD`, `KEYWORD_MAX_RESULTS`).
  - If no chunk overlaps the query at all, it falls back to the first chunks of the page.
- **Fast path.** When the total content is under `COMPRESSION_THRESHOLD=8000` characters and there are at most `max_results` pages, the filter is skipped.
- **Mode selection.** `select_context()` dispatches on `CONTEXT_FILTER`: auto, jev, keyword, embeddings or none. Every failure degrades to keyword.
- **The evidence behind it** (`evals/context_filter/README.md`, 28 tasks, fixed scrape replay):
  - Keyword with the relative threshold matched or beat embeddings: 14 wins, 8 ties, 6 losses head-to-head.
  - Plain top-10 BM25 lost to embeddings 7–12.
  - The threshold is what does the work: it lets the filter say "nothing else here is worth including".
- **Maps to:**
  - triage pre-filter, choosing which paragraphs of a long blog post or filing go to extract;
  - deep-dive and chat context packing.
- **Adopt:** copy `bm25_scores` and `LexicalContextCompressor.select`. That is about 60 lines and Apache-2.0. **S.**

### B. Replay-based filter benchmark (`evals/context_filter/collect.py`, `replay.py`, `judge.py`)
- **What it is.**
  - Record the exact `(sub_query, pages)` pairs once, then replay each filter strategy with the same writer model, so search noise is held constant.
  - Metrics:
    - SimpleQA accuracy;
    - context precision, where an independent mini-judge labels each chunk relevant or not;
    - blind pairwise preference. Each pair is run in both orders, and a win counts only if it holds in both.
- **Maps to:** our as-of evaluation for triage and extract. This is the same idea as an MLflow experiment over frozen inputs.
- **Adopt:** reimplement the method: freeze inputs, vary one stage, judge both orders. **S–M.**

### C. Retriever contract and entry-point plugins (`retrievers/base.py`, `actions/retriever.py`)
- **What it is.**
  - Retrievers are classes with `__init__(query, query_domains)` and `search(max_results)`, returning `[{href, body}]`.
  - A `requires_scraping` attribute declares whether a hit is a link that still needs fetching or content already fetched. It replaced a fragile `len(raw_content) > 100` heuristic, which had produced citations that could not be verified.
  - Third-party retrievers register through the entry-point group `gpt_researcher.retrievers`.
- **Maps to:** our connector framework. This validates a `returns_full_content` flag on connectors.
- **Adopt:** idea only. We already have connectors. **S.**

### D. MCP retriever with LLM tool selection (`retrievers/mcp/retriever.py`, `mcp/tool_selector.py`)
- **What it is.** A three-stage MCP retriever:
  1. List all tools across the configured servers.
  2. An LLM picks exactly k=3 tools. It returns JSON with `index`, `name`, `relevance_score` and `reason`. If that fails, a keyword fallback picks the tools.
  3. A tool-bound LLM runs the research and returns results as `{title, href, body}`.
- **Strategy flag.** `mcp_strategy` is `fast`, `deep` or `disabled`:
  - `fast` runs MCP once on the main query and caches the result for every sub-query;
  - `deep` runs MCP for each sub-query.
- **Cost guard.** If Tavily-MCP and a direct Tavily retriever are both configured, the MCP path is skipped to avoid paying twice.
- **Maps to:** the register agent and deep-dive agent when they call our MCP registry.
- **Adopt:** reimplement tool pre-selection, which saves tokens when the registry exposes many tools. **S.**

### E. Cost accounting (`utils/costs.py`)
- **What it is.**
  - Price tables per provider: `(patterns, $in/MTok, $out/MTok)` with first match winning, so `-mini` must come before the base model name.
  - Token counts come from the API-reported `usage_metadata`. Cache-read tokens are split out and charged at a discount (OpenAI 0.5×). There is an Anthropic-specific path with geo multipliers.
  - tiktoken estimation is only a fallback.
  - Every LLM call takes a `cost_callback`, which accumulates into `researcher.add_costs`, with per-step costs in `get_step_costs()`.
- **Maps to:** our €100 budget meter and the run fingerprint (§8a).
- **Adopt:** the pattern only. OpenRouter returns `usage.cost` directly, so prefer that and keep a pattern table only as a fallback. **S.**

### F. Deep-research recursion (`skills/deep_research.py`)
- **What it is.**
  - Breadth starts at 4 and depth at 2.
  - At each level the LLM returns `{"learnings":[{"insight","sourceUrl"}],"followUpQuestions":[...]}`.
  - On recursion, breadth becomes `max(2, breadth//2)`.
  - The context is trimmed to a word cap.
  - Descent stops early when a level returns zero successful results.
- **Maps to:** the deep-dive agent's exploration loop. The insight+sourceUrl pairing is a cheap version of our `Insight.evidence`.
- **Adopt:** idea only. Our deep dive should run on LangGraph. **S.**

## 4. Prompt and schema patterns worth copying
- **Sub-query prompt** (`prompts.generate_search_queries_prompt`):
  - asks for exactly N queries as a bare JSON list;
  - forbids search operators such as `site:` and `OR`, because many backends return nothing for them;
  - injects the current date;
  - injects the results of one prior search as context, so the queries are grounded in what is current.
- **Report prompt** (`generate_report_prompt`):
  - every substantive claim must carry an inline markdown-link citation, and sources that do not appear in the context must not be cited;
  - a deduplicated reference list goes at the end;
  - newer sources are preferred if they are trustworthy;
  - the model must "determine your own concrete and valid opinion". Useful for PM memos, but it must be paired with our verify step.
- **Curator prompt:** returns the same JSON list of sources, filtered. It explicitly says not to rewrite content, and to prioritise sources with numbers and statistics.
- **Robust parsing:** `json_repair` combined with `parse_json_markdown`, then a type check. Fall back to the unfiltered input; never to an empty context.

## 5. Pitfalls and anti-patterns
- **Citations are prompt-only.** Nothing checks that a cited URL supports the sentence. `add_references` just appends `visited_urls`, so the reference list includes pages that were never used. Our deterministic quote check is strictly stronger.
- **The curator echoes all content back through the LLM.** It sends the whole context with `max_tokens=8000`, which is expensive, and the output can truncate silently. Prefer IDs plus scores, as paper-qa does.
- **Fact-checking is weak.** `multi_agents/agents/fact_checker.py` checks a draft against `research_data` with one free-text call where the string "None" means accept. That is not a structured verifier.
- **Model fallback chain.** On a strategic-LLM error it retries with `max_tokens`, then falls back to the smart LLM. This hides failures and makes runs hard to reproduce.
- **Mutable default argument:** `_process_sub_query(scraped_data: list = [])`.
- **Context is passed as one large string.** Provenance is lost before the writer sees it: there is no chunk ID to cite, only a URL.
- **The best filter is a paid external API.** The `jev` filter needs a TypeSafe key, so it cannot be our default.
- **The defaults price everything as OpenAI.** `estimate_llm_cost` would misprice OpenRouter models unless `usage` is present.

## 6. Licence compatibility
Apache-2.0. Code can be copied into an MIT or Apache repo if we keep the NOTICE/attribution and mark the files we change. Recommended copies: `context/lexical.py` (BM25 and relative threshold), and possibly the `costs.py` structure.
