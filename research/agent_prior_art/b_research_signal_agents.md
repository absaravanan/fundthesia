# B. Research, signal and alert agents for analysts and PMs (raw notes, 2026-11-12)

Stars and last-push dates come from the GitHub API on 2026-11-12. None of these projects was run.

| Repo | Stars / last push | What it produces | Architecture | Grounding / provenance | Entities | Scheduling / alerts | Eval |
|---|---|---|---|---|---|---|---|
| [virattt/dexter](https://github.com/virattt/dexter) | ~27.8k / 2026-09 | Q&A answers, memos, DCF; WhatsApp gateway | Single "Claude-Code-style" plan→execute→self-check loop; loop detection and step limits; memory and compaction | JSONL scratchpad logging each tool call, its raw result and a summary; no inline citations | Ticker supplied by the user | `src/cron` heartbeat | Question set scored by an LLM judge, tracked in LangSmith |
| [FinRobot](https://github.com/AI4Finance-Foundation/FinRobot) | ~8.4k / 2026-10 | 13-chapter equity report with price target, range and confidence | V2 (PydanticAI): orchestrator → Data, Analysis, Modeling, Synthesis, Report agents; Bull/Bear/Judge | **32 pure-Python operators label figures "code-computed"; 6 audit operators raise data caveats** | User ticker | None | None published |
| [FinGPT](https://github.com/AI4Finance-Foundation/FinGPT) | ~21.6k | LoRA sentiment models (~0.88 F1 on FPB, about $17 to train); Forecaster predicts next-week direction | Model-centric, not agentic | — | Per-ticker Finnhub news | — | FPB/FiQA/TFNS/NWGI |
| [anthropics/financial-services](https://github.com/anthropics/financial-services) | ~41.2k / today | Plugins and Managed Agent templates: Earnings Reviewer, Market Researcher, Meeting Prep. Skills: thesis-tracker, catalyst-calendar, morning-note, earnings preview/analysis, idea generation, initiating coverage | Orchestrator with depth-1 sub-agents. **3-tier isolation: `transcript-reader` (Read/Grep only, untrusted docs, returns schema-validated JSON) → `model-updater` (read-only FactSet/Daloopa) → `note-writer` (only agent allowed to write)** | Comes from the connectors | 12 MCP connectors (FactSet, S&P/Kensho, Daloopa, Morningstar, Aiera, LSEG, PitchBook…) | Fan-out across the coverage list is left to your own orchestrator | None |
| [OpenBB](https://github.com/OpenBB-finance/OpenBB) (now openbq-org, ~75.4k) + agents-for-openbb (~400, archived) | — | Data layer for Python, Excel and MCP; Workspace copilot | Copilot SDK | **Citations point to dashboard widgets** | — | — | — |
| [financial-datasets/mcp-server](https://github.com/financial-datasets/mcp-server) | ~2.3k / stale 2025-06 | MCP for statements, prices and news | — | — | Ticker-keyed | — | — |
| [dgunning/edgartools](https://github.com/dgunning/edgartools) | ~2.8k / today | Typed parsing of 10-K/Q, 8-K items, Form 4, 13F, XBRL; live filings feed | Library plus Claude skill and MCP (also hosted at app.edgar.tools) | Accession numbers | `find()` resolves ticker/CIK | Live feed; can search by 8-K item | — |
| [GPT-Researcher](https://github.com/assafelovic/gpt-researcher) | ~30.7k / today | Cited report from 20+ sources | Planner → parallel executors → publisher; MCP retriever | Per-source summaries and citations | — | — | — |
| [langchain-ai/open_deep_research](https://github.com/langchain-ai/open_deep_research) | ~12.7k | LangGraph equivalent of the above | Supervisor plus researchers | Citations | — | — | — |
| [ZhuLinsen/daily_stock_analysis](https://github.com/ZhuLinsen/daily_stock_analysis) | **~71k** / today | Daily "decision dashboard" per watchlist across many markets | Pipeline plus an "ask a stock" agent (15 strategies) | News via SerpAPI/Tavily/Brave | `STOCK_LIST` watchlist | **GitHub Actions cron → WeChat, Feishu, Telegram, Discord, Slack, email: the clearest digest-bot pattern** | Backtest page; budget guardrails |
| [DemonDamon/FinnewsHunter](https://github.com/DemonDamon/FinnewsHunter) | ~1.5k / 2026-11 | News impact and sentiment scoring; Bull/Bear debate | Celery Beat crawls ~10 sources every minute; Milvus vectors plus a Neo4j graph | — | Tags "associated stock codes" (method undocumented) | Every minute | None |
| [juanjuandog/FinSight-AI](https://github.com/juanjuandog/FinSight-AI) | ~560 / 2026-09 | A-share research with confidence plus supporting and risk factors; event timeline | Hybrid retrieval (full-text + vector, RRF, rerank); RabbitMQ with leases, retries and DLQ | **Each report bound to `dataSnapshotHash`, `contextHash` and `reportVersion`, with an evidence trace** | Watchlist | Queue | Retrieval regression tests |
| AlphaAnalyst (kbhujbal) | ~50 / today | Cited memo with DCF and comps | Specialist agents via LiteLLM; **a skeptical reviewer runs on a different model** | **Claim-level exact source match; outputs `complete`/`partial`/`failed`; records accession number and source locators** | Ticker | — | Budget caps |
| [ValueCell](https://github.com/ValueCell-ai/valuecell) | ~11k / 2026-03 | DeepResearch agent; News Retrieval agent with scheduled delivery | Multi-agent, A2A protocol | — | — | Scheduled | — |
| [HYL-Dave/ArkScope](https://github.com/HYL-Dave/ArkScope) | 0 / active | Local-first workbench with watchlist scans | — | — | — | Collection schedules; alerts still planned | — |
| [QuantTradingOS/Sentiment-Shift-Alert-Agent](https://github.com/QuantTradingOS/Sentiment-Shift-Alert-Agent) | small | Alerts on sentiment shifts | — | — | — | Alerts | — |

## Entity linking: no maintained open-source news→ticker linker found
- Only datasets and benchmarks turned up: FNSPID (see the [CFM case study](https://huggingface.co/blog/cfm-case-study)), the [Polygon news-insights paper (arXiv 2407.15788)](https://arxiv.org/abs/2407.15788), phrase-ticker, the [LLM tickerization benchmark](https://hedgefundalpha.com/education/llm-tickerization-benchmark/) and FinEL. FMP has a [write-up of its ticker-linked news ingestion](https://site.financialmodelingprep.com/insights/data/how-we-built-a-tickerlinked-corporate-news-and-event-ingestion).
- The pattern the literature recommends: an LLM extracts mentions, then each mention is looked up in a maintained reference table (ticker/CIK/FIGI).
- 8-K alerting only exists as paid Apify actors. They output `event_type`, `confidence` and `evidence_text`.
- **No credible arXiv or AI-research tracker that outputs investment implications was found.**

## Patterns
1. Planner → parallel specialists → synthesiser.
2. A Bull/Bear/Judge debate used as a stand-in for verification.
3. Deterministic code computes the numbers; the LLM writes the prose.
4. The data layer is moving to MCP and skills.
5. Scheduling is cron plus a chat webhook, producing watchlist digests rather than event-triggered alerts.
6. Isolating untrusted documents (a sandboxed reader that returns schema-validated JSON) appears only in Anthropic's templates.

## Consistently missing
- **Entity resolution:** every project starts from a ticker the user supplies. None handles aliases, subsidiaries, private companies, or second-order exposure (suppliers, competitors).
- **Claim-level provenance:** only FinSight (snapshot hashes) and AlphaAnalyst (claim→passage matching) do this. Only TradingAgents keeps per-claim as-of time.
- **Signal-score validation:** confidence scores are asserted by the LLM and uncalibrated. Nobody tracks alert precision, novelty, or deduplication across days.
- **Evals:** where they exist, they are LLM-judge Q&A, retrieval regression, or sentiment F1. **No benchmark measures whether an alert mattered.**
- **Audience-specific outputs:** only Anthropic's skills separate formats (morning note, IC memo, thesis scorecard). None links alerts to holdings.
- **Event-driven thesis re-checks:** the flow "event → re-check a thesis pillar → alert only if the pillar changes" is not implemented end to end anywhere. Anthropic's thesis-tracker is the closest template, and it is manual.
- **Cost transparency:** rarely reported.
