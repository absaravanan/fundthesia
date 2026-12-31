# openai/openai-agents-python — examples/financial_research_agent

## 1. Facts
- **Repo:** ~30.6k stars. **Last commit:** 2026-11-11. **Licence:** MIT (LICENSE file, (c) 2025 OpenAI). **Language:** Python.
- **SDK deps:** `openai>=3,<4`, `pydantic>=2.12`, `griffelib`, `mcp>=1.30`, `requests`, `websockets`.
- **Example size:** 7 files, about 600 LOC. `manager.py` is 287 lines. Models are `o3-mini` (planner) and `gpt-5.6-sol` (search, writer, verifier). Specialists use the default model.

## 2. Architecture map (`examples/financial_research_agent/`)
- `main.py` → `FinancialResearchManager.run(query)` (`manager.py`), inside `trace(...)`.
- **Plan:** `agents/planner_agent.py`. Output `FinancialSearchPlan{searches:[{reason, query}]}`, with 5–`MAX_SEARCHES=15` terms.
- **Search fan-out:** `_perform_searches` runs `asyncio.create_task` per item, **truncated to `searches[:MAX_SEARCHES]` in code** (the host enforces the budget, not the model), and collects with `as_completed`. `search_agent` uses `WebSearchTool` and `ModelSettings(response_include=["web_search_call.action.sources"])`, and outputs `FinancialSearchSummary{summary ≤300 words}`.
- **Evidence object:** `FinancialSearchEvidence{query, reason, summary, sources:[{title,url}], retrieved_at}`. The sources are pulled **from the API response annotations** (`extract_url_citations` + `extract_web_search_source_urls` in `examples/web_search_utils.py`), not from model text. **A search with no sources is dropped** (`if not sources: return None`).
- **Write:** `writer_agent.clone(tools=[fundamentals_tool, risk_tool])`. The specialists are wrapped with `Agent.as_tool(..., custom_output_extractor=_summary_extractor)`, which returns only `.summary` text to the writer. Output `FinancialReportData{short_summary, markdown_report, follow_up_questions}`.
- **Verify → revise once → verify:** `_produce_verified_report`. If it is still unverified, `raise RuntimeError(...)` (it fails closed).

## 3. Reusable components

### A. Evidence-bounded verifier with an explicit URL allowlist (key piece)
- **File:** `agents/verifier_agent.py`, `manager._verification_input`.
- **Payload:** JSON `{original_query, research_cutoff, report, evidence[], allowed_source_urls: sorted(set(urls))}`.
- **Prompt essentials (paraphrased):**
  - Judge the report only against the supplied evidence, not your own memory.
  - Check material numeric and time-sensitive claims, internal consistency and caveats.
  - Compare citation URLs **exactly** against `allowed_source_urls`.
  - Treat anything published on or before the cutoff as available.
  - Separate *unsupported* from *contradicted*.
- **Schema:** `VerificationResult{verified: bool, issues:[{claim, category: Literal["unsupported","contradicted","stale_or_unreleased","other"], explanation, source_urls[]}]}`.
- **Our stage:** verify step 2 (cross-family judge) and digest QA.
- **Adopt:** copy the schema and prompt (MIT). Move exact URL membership and the date-cutoff check into **deterministic code before** the judge, so the judge only handles support and contradiction. **Effort: S.**

### B. Revise-once loop with fail-closed behaviour
- `REVISION_PROMPT` = writer prompt + "address every issue, remove claims that cannot be supported, preserve valid analysis, return a complete replacement report (not a patch); copy replacement URLs verbatim from `source_urls`; do not change path casing, language segments or query params."
- Exactly one revision, then a hard failure.
- **Our stage:** digest and deep-dive generation. Fail-closed maps to "drop the claim / hold the digest + inbox notification" rather than raising. **Effort: S.**

### C. Agents-as-tools with an output extractor
- `as_tool(tool_name, tool_description, custom_output_extractor)` lets the writer pull specialist write-ups while keeping control of the final structured output. Compare *handoffs*, which transfer control.
- **Our stage:** the deep-dive agent calls "exposure analyst" (lab→ticker) and "adoption analyst" (AI-team view) as tools. In LangGraph this is a subgraph wrapped as a tool that returns only a field. **Effort: S.**

### D. Host-enforced budget plus source-required evidence
- The plan is truncated in code, and search results without provider-returned sources are discarded.
- **Our stage:** deep-dive agent web search. It enforces a citation precondition cheaply. **Effort: S.**

## 4. Prompt/schema patterns
- **Planner:** each search item carries a `reason`, which is later passed to the searcher (`"Search term: …\nReason: …"`). This gives cheap intent conditioning.
- **Writer:** "Every material numeric or time-sensitive claim must include an inline Markdown citation using a URL supplied in the research evidence. Never invent or alter a source URL."
- **Specialist prompts:** one paragraph, "Keep it under 2 paragraphs", with a single-field `AnalysisSummary{summary}` output.
- The `research_cutoff` is passed to both writer and verifier. This is our as-of eval hook: set the cutoff to a historical date for replay.

## 5. Pitfalls
- **The URL allowlist and staleness are judged by an LLM** that is told to compare strings "exactly", which is a deterministic job given to a model.
- **`retrieved_at = self.research_cutoff`** (today's date), not the actual fetch or publish time. `stale_or_unreleased` therefore has no real publish dates to reason from. We must carry `published_at` per source.
- **Specialist tools only see what the writer chooses to pass**, not the evidence bundle. They can hallucinate, and their output is not cited.
- The search summary is model-written (≤300 words) and the verifier checks against that summary, not the source page. Errors in the summary propagate and get "verified". We should verify against fetched source text (our verbatim quote check).
- `except Exception: return None` silently drops failed searches, so there is no visibility into coverage loss beyond the counter.
- The verifier and writer use the same model family, so there is correlated blindness. Our design uses a cross-family judge.
- There is no eval harness in the example.

## 6. Licence
MIT is fully compatible. Copy the prompts and schemas with the copyright notice.
