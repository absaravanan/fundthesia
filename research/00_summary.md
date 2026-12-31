# Frontier Lab Intelligence — research pack (2026-11-11)


| File | Contents |
|---|---|
| [01_bit_capital.md](01_bit_capital.md) | The firm, funds, holdings, people, current AI views, who would use this |
| [02_references.md](02_references.md) | ~80 references: source APIs and limits, entity resolution, signal/impact research, extraction evaluation, domain reports |
| [03_competitors.md](03_competitors.md) | Competitor and solution landscape, comparison table, white space, ideas to borrow |
| [04_platform_review.md](04_platform_review.md) | explai, ather and asendia_jam: what to reuse, gaps, tool choices |
| [05_review.md](05_review.md) | **Review of 00–04:** missed window events (Anthropic S-1, OpenAI growth miss), source gaps, two-way exposure map, revised ground truth, cost corrections |
| [06_evals.md](06_evals.md) | How funds evaluate signals (IC, decay, multiple testing), event studies, research-copilot evals, **LLM look-ahead/memorization bias**, entity-resolution metrics, eval tooling; proposed eval stack |
| [11_bit_capital_deep.md](11_bit_capital_deep.md) | **Deep research on BIT:** frontier labs already drive their calls (6 Nov "Frontier Labs" section), how long BIT takes to react publicly to lab events, 16 lab-linked theses, holdings sensitivity, position-history backtest verdict (13F + HANSAINVEST reports, quarterly granularity), people and Aion; detailed notes in [bit_deep/](bit_deep/) |
| [12_github_agent_prior_art.md](12_github_agent_prior_art.md) | **GitHub benchmark of ~120 agentic fund-management projects** (trading sims, research copilots, digest bots, quant loops, live arenas, vendor templates, frontier trackers): patterns, failure evidence, our design vs the field, 9 things to borrow; raw tables in [agent_prior_art/](agent_prior_art/) |
| [13_repo_components.md](13_repo_components.md) | **Code-level deep dive of 18 popular repos** (TradingAgents, ai-hedge-fund, Vibe-Trading, TrendRadar, daily_stock_analysis, changedetection.io, Anthropic FS, Dexter, OpenAI/ADK finance agents, GPT-Researcher, open_deep_research, paper-qa, deepagents, RD-Agent, FinRobot, edgartools, zotero-arxiv-daily, OpenBB, plus Trading-R1): catalogue of 51 reusable components (RC1–RC51) with licence/adopt mode, stage, effort; per-repo notes in [agent_prior_art/deep/](agent_prior_art/deep/) |
| [10_bitcap_site_dashboards.md](10_bitcap_site_dashboards.md) | Screenshots of the 5 dashboard diagrams on bitcap.com (Human x AI platform, KPI-Forecasts, AI Agent, Data-Machine, Risk), how the site is built, UI patterns to reuse |

## Research scope
Build one shared core (**register → ingestion → extraction → scoring**) and two last-mile outputs:
- **PMs**: implications, tickers and theses.
- **AI team**: what to adopt, framed technically.

The core tracks frontier labs and their key people across blogs, model cards, X, arXiv, GitHub and talks over a ~3-month window. Every insight cites its primary source. Scores have to be validated, and noise suppressed.

Deliverables:
- A working repo or deployment, with schema and real data.
- A design doc of 10 pages or less, covering architecture, decisions, model choices, evals, cost, how you worked, and 3–5 real insights.

Budget: €100. Evaluation order: engineering, then product usefulness, then the design doc. Data science and domain knowledge must clear the bar.

## Top takeaways
1. **BIT Capital's book is mostly an AI-infrastructure book, but some holdings are exposed to disruption.** Hinge Health and Navan are AI-application names, where a lab capability jump is a moat threat (see 05_review §3.2).
   - Flagship top 10 (30.10.2026): AMZN, IREN, MU, Hinge, TSM, MSFT, Navan, LITE, SIMO, FCX.
   - Other funds add SK Hynix, Samsung, NVDA, AMD, plus bitcoin miners pivoting to neoclouds.
   - Lab signals map directly onto **neocloud, memory, optical, foundry, hyperscaler, power and AI-security** names.
2. **Their live debate is the use case.** October commentary cites "signs of slowing growth at some frontier labs". The Q3 quarterly argues that training slowdowns and safety work move demand from GPUs toward memory, storage and security. A system that tracks lab growth, compute deals, financing, training-pace and safety events, and the mix between inference and training answers the question the PMs are asking now.
3. **The AI-team user is the Aion team.** That is Carlos Bielsa (Chief AI Officer) and the AI engineers. Their stack is Anthropic Managed Agents, Claude Code, Codex, Databricks and AWS, with per-task model selection. AI-team alerts should feed model routing, cost and eval decisions.
4. **Source economics shape the design.**
   - X is now pay-per-use ($0.005 per post read). Nitter is unreliable.
   - arXiv allows 1 request per 3 seconds.
   - Anthropic has no RSS feed; OpenAI and DeepMind do.
   - Papers with Code has shut down; Hugging Face papers is its successor.
   - OpenAlex is now credit-based.
   - With €100, the plan is: scope a small X handle list, use free sources wherever possible, and add Bluesky as a supplement.
5. **Entity resolution.** Start with links people declare themselves: personal sites, GitHub `twitter_username`, ORCID, Semantic Scholar author IDs. Then use probabilistic matching (Splink/Fellegi-Sunter, S2AND features).
6. **Evaluation recipe:**
   - Hand-label a gold set and report kappa.
   - Measure citation precision and recall in the style of ALCE.
   - Check atomic facts in the style of FActScore.
   - Use an LLM judge from a different model family (to avoid preference leakage), calibrated on the gold set (ARES/PPI).
   - Measure ranking with NDCG@k and precision@k.
   - Use OpenReview acceptances, Epoch data and later press coverage as proxy ground truth, including lead time to mainstream coverage.
7. **Competitive white space.**
   - No product links **person → lab → model → capability → ticker**, or reads talent moves as capability signals.
   - None serves PMs and engineers from one evidence base.
   - Closest pieces: Zeki/Specter/Harmonic (talent), Emergent Mind / HF Papers (research buzz), AlphaSense/Bloomberg (tickers), SemiAnalysis and AI News (human and automated digests).

## Open verification items
- AUM is €3.0bn on the homepage. A €3.2bn figure appears elsewhere.
- Marcel Oldenkott's Co-CIO title is not on the team page.
- Data-volume figures differ between site pages.
- The pre-IPO Anthropic/OpenAI "crossover fund" is mentioned only in a podcast description.
- Vendor pricing is mostly third-party estimates.
