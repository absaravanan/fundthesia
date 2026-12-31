# How open-source projects use agents for fund management: GitHub benchmark (2026-11-12)

**Scope.** About 150 repos and papers swept, of which about 120 were profiled across 7 lanes. Detailed tables are in [agent_prior_art/](agent_prior_art/):

| Lane | File | What's in it |
|---|---|---|
| A | [a_trading_agents.md](agent_prior_art/a_trading_agents.md) | Multi-agent "AI hedge fund" and trading systems (TradingAgents, ai-hedge-fund, FinRobot, Vibe-Trading, ALTA, FINSABER…) |
| B | [b_research_signal_agents.md](agent_prior_art/b_research_signal_agents.md) | Research, signal and alert agents for analysts (Dexter, Anthropic FS, daily_stock_analysis, FinSight, edgartools…) |
| C | [c_benchmarks.md](agent_prior_art/c_benchmarks.md) | Benchmarks, live arenas and look-ahead research (DeepFund, AMA, LiveTradeBench, StockBench, Prophet Arena, FinCAD…) |
| D | [d_quant_alpha_agents.md](agent_prior_art/d_quant_alpha_agents.md) | Quant, alpha-mining and allocation agents (RD-Agent, AlphaAgent, QuantaAlpha, LLM_QUANT_FACTORY, inalpha, optimizer…) |
| E | [e_vendor_templates_mcp.md](agent_prior_art/e_vendor_templates_mcp.md) | Vendor reference agents (Anthropic, OpenAI, Google ADK, AWS, Microsoft, LlamaIndex) and finance MCP servers |
| F | [f_frontier_trackers.md](agent_prior_art/f_frontier_trackers.md) | AI/tech trackers, the closest analogues to our system (AINews, TrendRadar, zotero-arxiv-daily, changedetection.io, Epoch…) |
| G | [g_long_tail.md](agent_prior_art/g_long_tail.md) | 37 long-tail repos from awesome lists and GitHub topics (atlas-gic, TraderHarness, tradememory, OpenAlice…) |

**Caveats.** Star counts come from the GitHub API on 2026-11-12. All performance figures are self-reported unless marked otherwise. Some newer repos may have inflated stars.

---

## 1. The landscape in one picture

| Archetype | Flagship examples (stars) | What the agents do | Closest to us? |
|---|---|---|---|
| **AI hedge fund / trading firm sim** | TradingAgents (122k), ai-hedge-fund (65k), Vibe-Trading (38k), TradingAgents-CN (33k), FinRobot (8k) | Analysts run in parallel, then a bull/bear debate, then a trader, a risk team and a PM decision | Low. They decide on a ticker you hand them; they never discover events |
| **Research copilot / memo writer** | Anthropic financial-services (41k), Dexter (28k), GPT-Researcher (31k), OpenAI financial_research_agent | Planner, then parallel specialists, then writer, then verifier; produces cited memos | Medium. Good fit for our deep-dive and digest agents |
| **Scheduled digest / alert bot** | daily_stock_analysis (71k), TrendRadar (64k), AINews (closed pipeline), zotero-arxiv-daily (6k) | Cron, then fetch, then LLM score/summarise, then push to Slack/email | **High.** Same shape as our ingest → triage → digest |
| **Quant hypothesis loop** | RD-Agent + Qlib (15k/50k), AlphaAgent, QuantaAlpha, QuantGPT | Hypothesis, then code, then backtest, then feedback stored in a knowledge base | Medium. Use for score and signal validation |
| **Benchmarks / live arenas** | DeepFund, AMA, LiveTradeBench, AI-Trader, StockBench, Prophet Arena | Forward-tested agents scored against buy-and-hold or market odds | High for our eval design |
| **Data and connectors** | OpenBB (75k), edgartools, sec-edgar-mcp, Massive/AlphaVantage MCP, Epoch CSVs, changedetection.io (36k) | MCP and tool layer | Plug-in components |

**Main finding.** Agentic fund-management projects on GitHub split into two groups:
- **Decision engines** that start from a ticker you supply.
- **Digest bots** that rank items by LLM relevance or popularity.

**No project we found** does event discovery → entity resolution (person/lab/model) → ticker exposure → validated score → audience-specific alert. That chain is our whole design, and it matches the white space [03_competitors.md](03_competitors.md) found among commercial products.

---

## 2. How they solve it: recurring design patterns

1. **Firm-mimicking roles.** Analysts (fundamentals, news, sentiment, technical) run in parallel, then a bull/bear debate, then a trader, then a risk debate, then a PM. Used by TradingAgents, FinCon, FinRobot V2, Vibe-Trading, FinGenius, Microsoft InvestAI and atlas-gic (25+ agents in 4 layers).
2. **Persona ensembles.** "Buffett / Munger / Burry" agents act as diverse alpha models, combined by vote or weight. Used by ai-hedge-fund, ai-berkshire and Fincept.
3. **The LLM proposes, deterministic code decides.** This is the clear 2025–26 trend:
   - ai-hedge-fund rewrote portfolio construction and risk as pure functions.
   - FinRobot labels every number as computed by code.
   - QuantDinger's LLM is an optional filter that fails open.
   - SilvioBaratto/optimizer enforces the LLM/maths split with import-boundary tests.
   - chase-manning/ai-hedge-fund fails closed.

   This is the same rule as our §5 ("pipeline fetches and does the arithmetic; the LLM reads and writes").
4. **Vendor reference architecture (Anthropic, OpenAI, ADK, AWS all converge):**
   - One orchestrator over **depth-1** sub-agents.
   - Read-only MCP connectors.
   - Methodology kept as versioned skills or markdown.
   - Structured `{claim, source}` intermediate outputs.
   - A verifier or critic pass.
   - **Least-privilege isolation for untrusted documents** (Anthropic: the reader has Read/Grep only, no connectors, and returns schema JSON; only one leaf can write).
   - Draft-only output with human sign-off.
5. **Two model tiers.** A cheap model for gathering and a deep model for decisions, as in TradingAgents' quick/deep split. Our per-role env vars (§6) do the same.
6. **Reflection memory scored against outcomes.** TradingAgents, FinMem and FinCon settle past decisions against realised alpha and feed the lessons back. tradememory-protocol recalls losses first, before a new action. atlas-gic treats "prompts as weights, Sharpe as loss", keeping or reverting prompt edits with git.
7. **Hypothesis → code → backtest → knowledge-base loop.** Used by RD-Agent(Q) and its descendants:
   - AlphaAgent adds originality, story-alignment and complexity penalties.
   - LLM_QUANT_FACTORY and inalpha add DSR/PBO/FDR, a sealed holdout the LLM never sees, and decay watch.
8. **Cron plus chat webhooks for delivery.** daily_stock_analysis uses GitHub Actions; TrendRadar and changedetection.io use Apprise and ntfy. Almost all alerts are **watchlist digests, not event-triggered**.
9. **Audit and reproducibility.** Patterns seen:
   - a prompt-response cache that makes reruns cost $0 (ai-hedge-fund)
   - hash-chained ledgers
   - sha256 data manifests (ai-market-maker)
   - `dataSnapshotHash`/`contextHash` per report (FinSight)
   - fingerprinted runs (TraderHarness)
   - each cycle's prompt, memory and response published (LLM_trader)

## 3. Where they fail (evidence, not opinion)

| Failure | Evidence |
|---|---|
| **Backtests too short to mean anything** | TradingAgents' paper: 3 months, 3 tickers, Sharpe 5.6–8.2. The authors admit the numbers are implausible. |
| **Alpha disappears under rigorous re-testing** | FINSABER (KDD 2026) re-ran 2004–24 without survivorship bias. FinMem and FinAgent show no significant alpha, and buy-and-hold often wins on Sharpe. |
| **Live results are sobering** | DeepFund: most of 9 LLMs lost money live. AMA: on TSLA no agent beat buy-and-hold. AI-Trader: weak risk control. Alpha Arena: GPT-5 about −62%. |
| **The LLM's memory leaks the future** | Lopez-Lira et al.: telling the model the date fails, and masking names fails. Gao et al.'s LAP test shows inflation. FinCAD cut memorised in-sample returns by up to 67%. |
| **General benchmark rank does not predict trading skill** | LiveTradeBench: LMArena rank does not predict P&L. AMA: architecture matters more than the backbone model. |
| **Debate and persona layers add cost without proven gain** | 11+ LLM calls and 20+ tool calls per decision; no ablation published anywhere. |
| **Confidence scores are LLM-asserted and uncalibrated** | No research or alert project tracks alert precision, novelty or cross-day dedup. **No benchmark measures whether an alert mattered.** |
| **No entity resolution** | Every system starts from a ticker the user supplies. There is no maintained open-source news→ticker linker, and no talent tracker. |
| **Vendor templates ship no evals** | Only Google ADK (trajectory evals) and Dexter (LLM judge) ship evals. **No one ships as-of or look-ahead-safe evals.** |

## 4. Where our design stands against the field

| Concern | Best practice found | Our design ([../design/ARCHITECTURE.md](../design/ARCHITECTURE.md)) | Verdict |
|---|---|---|---|
| LLM vs code split | ai-hedge-fund rewrite, optimizer, chase-manning | §5 table: code fetches, scores and alerts; the LLM reads and writes | **At parity** |
| Claim grounding | Anthropic `{claim, source}` + QC; AlphaAnalyst claim→passage; FinSight snapshot hash | §4.3: verbatim-quote check against stored raw text, register entity check, cross-family judge | **Ahead.** Most only cite at document level |
| Look-ahead / memorisation | Post-cutoff windows (StockBench), live arenas, blind mode (ai-hedge-fund), LAP test, FinCAD | §8.4 calibration vs held-out post-cutoff split, recall probe, §8.6 anonymisation ablation, §8.5 as-of replay | **Ahead of every repo surveyed.** Only ALTA and TraderHarness come close |
| Score validation | Prophet Arena Brier/calibration; LLM_QUANT_FACTORY DSR/PBO; event studies | §4.4 logistic model with ≤4 features vs baselines, bootstrap CI; §8.7 event study + permutation test | **Ahead.** Nobody else validates "importance" |
| Entity resolution | None in finance; OpenAlex/ORCID/Epoch/Wikidata as building blocks | §4.1 register with declared links + Splink | **White space; ours** |
| Audience-specific output | Only Anthropic skills (morning note vs IC memo) | §4.5 PM vs AI-team lens, format and cadence | **Ahead** |
| Untrusted-document isolation | Anthropic 3-tier reader / updater / writer | Not explicit | **Gap: borrow** |
| Thesis tracking | Anthropic thesis-tracker skill (manual); OpenAlice thesis-as-Issue with falsifiers | §8.10 thesis review, `theses.yaml` | **Partial: borrow falsifiers** |
| Forecast scoring | Prophet Arena / FutureX: dated probabilistic claims, resolved later, Brier | §8.10 alert → implication → outcome table | **Partial: formalise as Brier** |
| Decay / originality | inalpha decay watch, AlphaAgent originality, AlphaForge dynamic weights | §4.4 novelty = 1 − similarity over 90 days | **Partial** |
| Reproducibility | Prompt-response cache, sha256 data manifests, run fingerprints | Replayable changelog, as-of replay | **At parity; add a run fingerprint** |
| Cost transparency | LLM_trader reports P&L net of LLM cost; daily_stock_analysis budget guardrails | §8.9 $ per kept alert | **Ahead** |
| Lab-page monitoring | changedetection.io with LLM diff summaries + Apprise | Crawl4AI + browser-use | **Option:** changedetection.io for Anthropic pages (no RSS) |
| Paper relevance | zotero-arxiv-daily time-decayed similarity to a seed library; arxiv-sanity SVM | Triage LLM | **Borrow as a cheap pre-filter/baseline** |

## 5. Concrete things to borrow (ranked by value per hour)

1. **Dated probabilistic claims plus Brier score** (Prophet Arena / FutureX). Every PM alert stores `p(direction)` and `horizon` at send time. Score these with Brier and a reliability diagram once they resolve. This gives a calibration metric no competitor has and reuses the §8.10 table. *Effort: small.*
2. **A falsifier field on each thesis-touching alert** (OpenAlice). Add "what would prove this wrong" to the PM format, alongside the counter-reading already in §8.10. *Effort: prompt + schema.*
3. **Untrusted-reader isolation** (Anthropic earnings-reviewer). The extraction call that reads crawled pages and X posts gets no tools and must return schema-validated JSON with capped strings. Only digest agents can write. This answers prompt-injection questions about scraping. *Effort: small. It fits §8b Compliance.*
4. **Run fingerprint** (TraderHarness / ai-market-maker / FinSight). Hash (source snapshot IDs, prompt versions, model IDs, config) for each pipeline run and print it in the eval report. *Effort: small.*
5. **Prompt-response cache keyed on (role, model, prompt hash)** (ai-hedge-fund). As-of replays and ablations become free to re-run, which matters on a €100 budget. *Effort: small, if ather does not already have one.*
6. **Time-decayed embedding similarity to a seed corpus** (zotero-arxiv-daily). Use BIT's thesis docs and lab-linked papers as the seed. This is a free "relevance" baseline to beat in §4.4, next to recency-only and engagement-only. *Effort: small.*
7. **changedetection.io for Anthropic, pricing and careers pages.** It is off the shelf, has LLM diff summaries, and its careers-page diffs feed `hiring_shift`. *Effort: small. Optional, since Crawl4AI already exists.*
8. **Decay watch on alert types** (inalpha). Track rolling hit rate per insight `type`, and down-weight a type whose event-study |AR| decays. *Effort: medium; later.*
9. **Ablation we can claim that nobody has published:** debate on vs off. If we ever add a bull/bear counter-reading agent, report its marginal precision. Every repo that uses debate skips this test. *Effort: medium; optional.*

**Do not copy:**
- Persona investor agents (weak prior, token-heavy).
- Full trader / risk-team role-play (we do not trade).
- Self-reported Sharpe tables.
- Copying our design onto a vendor codebase (AVA, Agent Bricks, InvestAI are too heavy or cloud-locked).

## 6. Lines for the design doc
- "We surveyed ~120 open-source agentic finance projects. They are either decision engines that start from a user-supplied ticker, or digest bots that rank by LLM relevance or popularity. None resolves people, labs and models to tickers, and none validates whether an alert mattered."
- "Live arenas (DeepFund, AMA, LiveTradeBench) and a 20-year re-test (FINSABER) show LLM trading agents rarely beat buy-and-hold. So we do not claim P&L. We claim **lead time, calibrated relevance and verified citations**, measured only on events after each model's training cutoff."
- "We adopt the vendor-converged pattern (orchestrator, depth-1 sub-agents, read-only MCP, `{claim, source}` outputs, isolated reader, human sign-off) only where agents add judgement. Everything else is code, which is the same conclusion the largest repos reached in their 2026 rewrites."
