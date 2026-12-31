# E. Vendor reference agents and the finance MCP ecosystem (raw notes, 2026-11-12)

Source: GitHub API and READMEs, 2026-11-12.

## Vendor reference implementations

| Vendor / repo | Stars / activity | Architecture | Guardrails | Grounding | Evals |
|---|---|---|---|---|---|
| **Anthropic** [anthropics/financial-services](https://github.com/anthropics/financial-services) | ~41k / today | 10 agents: Pitch, Meeting Prep, Market Researcher, Earnings Reviewer, Model Builder, Valuation Reviewer, GL Reconciler, Month-End Closer, Statement Auditor, KYC. Each ships both as a Cowork/Claude Code plugin and as a Managed Agent template (`managed-agent-cookbooks/<slug>/agent.yaml`). An orchestrator calls depth-1 leaf workers (`callable_agents`); `handoff_request` events are routed by `scripts/orchestrate.py`. Example: Market Researcher runs `sector-reader` → `comps-spreader` → `note-writer`. | **The strongest of the set.** A 3-tier split against prompt injection: the reader has Read/Grep only and no connectors, and exactly one leaf can write. The reader returns schema-validated JSON (`additionalProperties:false`, regex-capped strings). Every output is staged for human sign-off. | **Every fact is a `{claim, source}` pair.** QC skills (`ib-check-deck` + `extract_numbers.py`, `audit-xls`) check numbers against sources. | None. `check.py` only lints the repo. |
| **OpenAI** [Agents SDK `financial_research_agent`](https://github.com/openai/openai-agents-python/tree/main/examples/financial_research_agent) | ~31k | Planner → parallel search → writer that calls fundamentals and risk agents as tools → **verifier agent that flags inconsistencies and missing sourcing** | — | Verifier pass | Tracing only |
| **OpenAI** [cookbook multi-agent-portfolio-collaboration](https://github.com/openai/openai-cookbook/tree/main/examples/agents_sdk/multi-agent-portfolio-collaboration) | ~77k | A "Head PM" hub runs Fundamental, Macro and Quant specialists in parallel (`asyncio.gather`), then a memo editor. Data from a Yahoo MCP, Code Interpreter, web search and FRED. | A disclaimer in the prompt | — | Tracing only |
| **Google** [ADK financial-advisor](https://github.com/google/adk-recipes/tree/main/contrib/python/financial-advisor) | ~10.6k | A coordinator runs Data, Trading, Execution and Risk agents in sequence. User risk profile is kept in session state. | Disclaimer | — | **Ships an eval set (`eval/data/*.test.json`) scored on tool trajectory and response match by `AgentEvaluator`.** |
| **AWS** [sample-agentic-value-accelerator](https://github.com/aws-samples/sample-agentic-value-accelerator) | ~72 | Bedrock AgentCore "FSI Foundry": 35 PoCs, 9 reference apps, 22 templates, Terraform | Compliance agent; governance guidance | — | — |
| **AWS** [sample-genai-market-data-analysis](https://github.com/aws-samples/sample-genai-market-data-analysis) ([blog](https://aws.amazon.com/blogs/industries/automate-investment-research-using-strands-agents-on-bedrock-agentcore/)) | small | Strands agents: planner, financial analyst, market-data analyst, coder, chart builder, **critic** | Cognito | Critic | — |
| AWS (older) financial-analysis-multi-agent-collaboration | 40, stale | Bedrock supervisor over quant, news and summariser agents | — | — | — |
| **Microsoft** [Agentic-AI-Investment-Analysis-Sample](https://github.com/Azure-Samples/Agentic-AI-Investment-Analysis-Sample) | 118 / 2026-02 | Microsoft Agent Framework. Financial, Risk, Market and **Compliance** analysts debate, plus a what-if workflow. Cosmos DB, FastAPI with SSE, workflow UI. | Compliance role | — | — |
| **LlamaIndex** [template-workflow-classify-extract-sec](https://github.com/run-llama/template-workflow-classify-extract-sec), [sec-insights](https://github.com/run-llama/sec-insights) | 2.6k (sec-insights, stale) | Classify the filing type, extract to a schema, review UI. Full-stack RAG over filings. | — | **Page-level citations** | — |
| **LangChain** [deepagents](https://github.com/langchain-ai/deepagents), open_deep_research | 31k / 12.7k | Supervisor plus sub-agents, virtual filesystem, HITL interrupts. No finance template. | HITL | — | — |
| **CrewAI** [stock_analysis](https://github.com/crewAIInc/crewAI-examples/tree/main/crews/stock_analysis) | 6.2k (repo) | Sequential research → financial → advisor crew | None | — | None. Demo quality. |
| **Databricks** Agent Bricks ([blog](https://www.databricks.com/blog/mcp-powered-financial-ai-workflows-databricks)) | No repo | Supervisor over Genie (text-to-SQL) and Knowledge Assistant; Unity Catalog MCP | Unity Catalog governance | — | — |

## Finance MCP servers

| Server | Repo / stars | Notes |
|---|---|---|
| OpenBB MCP | Inside OpenBB (~75k) | 100+ providers (SEC, FRED, EIA…). Best free aggregator. |
| financial-datasets | [mcp-server](https://github.com/financial-datasets/mcp-server) 2.3k, stale | Paid API |
| Alpha Vantage | [alpha_vantage_mcp](https://github.com/alphavantage/alpha_vantage_mcp) 227 | Official; hosted remote option |
| Massive (formerly Polygon) | [mcp_massive](https://github.com/massive-com/mcp_massive) 401 | Official |
| yfinance | [yfinance-mcp](https://github.com/narumiruna/yfinance-mcp) 209 | Scraper; development use only |
| SEC EDGAR | [sec-edgar-mcp](https://github.com/stefanoamorelli/sec-edgar-mcp) 387 | Filings, XBRL, insider data, with references for citation |
| FactSet, S&P/Kensho, LSEG, PitchBook, Morningstar, Moody's, Daloopa, Aiera | Hosted only; endpoints in Anthropic's `.mcp.json` | Closed; requires an entitlement |

## Synthesis: the 2026 vendor-blessed reference architecture
1. **One orchestrator over shallow (depth-1) sub-agents** (planner, analysts, untrusted reader, writer, verifier), with specialists running in parallel.
2. **Data comes through read-only MCP connectors.**
3. **Firm methodology lives in versioned skills/markdown files**, kept separate from code.
4. **Intermediate outputs are structured `{claim, source}` JSON.** The writer composes only from these, and a verifier checks numbers before anything is released.
5. **Least privilege against prompt injection:** the document reader has no connectors, and only one leaf can write.
6. **Draft only, with a human sign-off gate.**
7. **Tracing is everywhere and evals are the weak spot.** Only ADK and Dexter ship eval suites. **No vendor ships as-of or look-ahead-safe evaluation.**

## Reuse plan for a small team
- **Fork the pattern:** Anthropic market-researcher / earnings-reviewer (agent.yaml, sub-agent split, isolation table, `{claim, source}` output schema, QC skills).
- **Copy:** OpenAI's planner → search → analysts-as-tools → writer → verifier loop.
- **Copy:** ADK's eval-set format and Dexter's LLM-as-judge runner, then add your own as-of dataset.
- **Plug in:** OpenBB MCP and sec-edgar-mcp as free data sources; FactSet or LSEG later.
- **Skip:** AVA, Agent Bricks and InvestAI as codebases, and CrewAI stock_analysis. Borrow InvestAI's compliance role.
