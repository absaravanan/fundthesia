# F. Frontier / tech-intelligence trackers: closest analogues to our system (raw notes, 2026-11-12)

Stars and last-push dates are from the GitHub API on 2026-11-12. Rows marked "unverified" were not confirmed against a README.

## 1. AI news digests

| Project | Stars / push | Sources | Pipeline | Ranking and dedup | Output |
|---|---|---|---|---|---|
| smol.ai AINews ([web](https://news.smol.ai), [archive](https://buttondown.com/ainews/archive/)) | Only the web code is open (`ainews-web-2025`, 48 stars) | About 433 X accounts, 7 subreddits, 34 Discords (225 channels) | **Hierarchical summary of summaries:** channel → server → top recap. Twitter recap used Claude, best of 4 runs | Not published. **Each issue states how many sources it covered** | Email, web |
| [sansan0/TrendRadar](https://github.com/sansan0/TrendRadar) | **~63.6k** / 2026-11 | Hot lists from 11 platforms (newsnow) plus RSS | Keyword DSL (required, excluded, regex) **or an LLM interest file that scores each item against `min_score`**. Summaries, sentiment and translation via LiteLLM with fallbacks. MCP server. One SQLite file per day | Cross-platform "heat" score, rank timelines, trend arrows, "new" markers. **URL normalisation, guid matching, and a push ledger so nothing is sent twice** | Slack, Telegram, email, Feishu, ntfy, webhook, Pages |
| [666ghj/BettaFish](https://github.com/666ghj/BettaFish) + MindSpider | ~42.7k / 2026-10 | Chinese social media | Framework-free agents (query, media, insight, report) with a forum-style debate step | — | Reports |
| [finaldie/auto-news](https://github.com/finaldie/auto-news) | 915 / 2025-07 | Tweets, RSS, YouTube, Reddit, web | LangChain interest filter (claims to remove "80%+ noise"), weekly top-k, DAGs | Undocumented | Notion |
| [eugeneyan/news-agents](https://github.com/eugeneyan/news-agents) | 334 | HN and other feeds | **One sub-agent per source (MCP + tmux)** | — | — |
| Folo (39k), RSS-GPT (356), gpt-newspaper (1.5k) | — | RSS | Readers with summaries | — | — |

## 2. Paper trackers

| Project | Stars / push | Relevance method | Notes |
|---|---|---|---|
| [karpathy/arxiv-sanity-lite](https://github.com/karpathy/arxiv-sanity-lite) | 1.7k / dormant | **TF-IDF plus a per-user SVM on tagged papers.** No LLM | Cheap, explainable baseline |
| [TideDra/zotero-arxiv-daily](https://github.com/TideDra/zotero-arxiv-daily) | 6.2k / 2026-11 | **Embedding similarity to the user's Zotero library, time-decay weighted** | gpt-4o-mini TL;DR. Runs on GitHub Actions with SMTP; only API calls cost money |
| [dw-dengwei/daily-arXiv-ai-enhanced](https://github.com/dw-dengwei/daily-arXiv-ai-enhanced) | 3k | Keyword and author highlighting | DeepSeek at about ¥0.2/day; output on Pages |
| ArxivDigest | 472 / stale | LLM rates each paper 1–10 against a natural-language interest | Email |
| ChatPaper | 20k | — | Single-paper summary and review |
| [Future-House/paper-qa](https://github.com/Future-House/paper-qa) | 9.6k / 2026-11 | Agentic RAG with evidence re-ranking and citations | **Validated on LitQA**; best component for cited claims |
| ai2-scholarqa-lib (289), OpenScholar (1.7k) | — | Synthesis over Semantic Scholar | — |
| HF Daily Papers | API `/api/daily_papers` | **Community upvotes serve as a free importance label** | Only tiny bots wrap it |
| paperswithcode-data | 950 | Frozen dump linking papers to code and benchmarks | PwC has shut down |

## 3. GitHub momentum
- [pingcap/ossinsight](https://github.com/pingcap/ossinsight) (2.5k): 10B+ GH Archive events, trending repos, collections, NL→SQL. The velocity formula is not published. Storing the data in TiDB is unverified.
- star-history (9.7k): curves only.
- **Gap:** neither detects bots or star farms, and neither attributes repos to orgs.

## 4. Model releases and benchmarks
- **Epoch AI** ([data](https://epoch.ai/data/ai-models-documentation)): `all_ai_models.csv` (3,000+ models, CC-BY, updated daily) with org, country, compute, params, date and notability. **The best seed for lab→model→compute links.**
- Leaderboards: LMArena/FastChat (39.5k), LiveBench (1.4k), OpenCompass (7.6k), Arena-Hard-Auto (stale), Vectara hallucination leaderboard (3.3k).
- **No maintained open model-release tracker exists.** The repos that claim to be one are 0-star hobby projects.

## 5. Talent movement
- **No open tracker exists.** CSRankings (3.2k) maps authors to institutions. OpenAlex is CC0 but lags on industry affiliations.
- The rest is commercial: [Crustdata](https://crustdata.com/blog/monitor-talent-moves-between-ai-labs) and [Keenable SELECT](https://select.keenable.ai/r/frontier-ai-researcher-moves-since-2025/kVmo3fZyoLjuJnjBQ9UTZg) (whose counts of moves vary from 14 to 64). SignalFire's method of matching GitHub contributors to employment feeds is published, but its code is not.

## 6. Company and page monitoring
- **[changedetection.io](https://github.com/dgtlmoon/changedetection.io)** (35.8k, active): diffs pages, including Playwright-rendered ones. **Bring-your-own-key LLM change summaries and AI-defined notification rules.** Apprise to 85+ channels, plus MCP. **A good fit for lab blogs, model/docs/pricing pages and careers pages, especially Anthropic, which has no RSS feed.**
- Huginn (50.5k): event-agent graph, no LLM.
- SpiderFoot (24.5k): OSINT entity graph; its data model is reusable.

## 7. Deep-research agents (on-demand "explain this signal")
GPT-Researcher (30.7k), [open_deep_research](https://github.com/langchain-ai/open_deep_research) (12.7k, Deep Research Bench), STORM (31.9k, stale, human eval), DeerFlow (85k), dzhng/deep-research (19.9k), Zilliz deep-searcher (8.4k), Salesforce EDR (1.2k), Exa company-researcher (1.5k).

## 8. VC sourcing agents
Nothing credible is open source. FastVC and venture_analyst are toys. [Eastwind](https://eastwind.substack.com/p/the-anatomy-of-a-data-driven-sourcing) publishes a method only. Harmonic-style signals remain proprietary.

## Synthesis
- **Ranking is one of three things:** an LLM relevance score, embedding similarity to a profile, or platform popularity. Only paper-qa, open_deep_research and STORM validate quality, and **none backtests "importance" against later outcomes.**
- **Reusable building blocks:**
  - changedetection.io for lab pages
  - newsnow and TrendRadar collectors
  - the HF Daily Papers API and arXiv OAI-PMH
  - GH Archive / OSS Insight
  - Epoch CSVs
  - zotero-arxiv-daily's time-decayed similarity, using the fund's thesis papers as the seed corpus
  - the arxiv-sanity SVM baseline
  - AINews hierarchical summaries with source counts
  - TrendRadar's push ledger and rank timeline
  - paper-qa for cited technical claims
  - Apprise for delivery
- **White space** (each item matches a pillar of our design):
  1. Entity resolution across people, labs, models and companies, built from OpenAlex/ORCID, Epoch org, HF org IDs, Wikidata QIDs and a hand-built ticker map.
  2. Talent-flow signals from affiliation deltas, GitHub org membership, X bio diffs and author pages.
  3. A model → capability ontology that normalises Epoch, LMArena, LiveBench and model cards.
  4. Mapping capabilities to ticker exposure (supply chain, compute buyers, distribution partners).
  5. Novelty and importance scores validated against later events.
  6. A bitemporal provenance graph (event time vs ingest time).
