# Reference documents for building Frontier Lab Intelligence

URLs checked 2026-11-11. `[V]` = HTTP 200 and title matched; `[V*]` = site exists but bot-blocked during check; `[U]` = unverified. ⏱ = time-sensitive fact.

## A. Data sources and access

### arXiv
- arXiv API manual [V] — https://info.arxiv.org/help/api/index.html
- arXiv API Terms of Use [V] — https://info.arxiv.org/help/api/tou.html — ⏱ **max 1 request / 3 s, single connection** across API+OAI-PMH+RSS; metadata CC0, PDFs copyrighted.
- OAI-PMH (incremental harvest by date) [V] — https://info.arxiv.org/help/oa/index.html, endpoint https://oaipmh.arxiv.org/oai
- RSS per category [V] — https://info.arxiv.org/help/rss.html (e.g. https://rss.arxiv.org/rss/cs.LG)
- Bulk data / Kaggle dataset for backfill [V] — https://info.arxiv.org/help/bulk_data.html, https://www.kaggle.com/datasets/Cornell-University/arxiv
- arxiv.py wrapper [V] — https://github.com/lukasschwab/arxiv.py

### Scholarly graphs (author IDs, affiliations)
- Semantic Scholar API [V] — https://www.semanticscholar.org/product/api — ⏱ keyed start at 1 req/s.
- S2 Graph API docs [V] — https://api.semanticscholar.org/api-docs/graph — disambiguated `authorId`, h-index, paper lists.
- s2-folks (examples, known issues) [V] — https://github.com/allenai/s2-folks
- The Semantic Scholar Open Data Platform (2023) [V] — https://arxiv.org/abs/2301.10140
- OpenAlex docs / Authors [V] — https://docs.openalex.org/, https://docs.openalex.org/api-entities/authors — affiliation changes = talent signal.
- OpenAlex rate limits [V] — https://help.openalex.org/how-to-use-the-api/rate-limits-and-authentication — ⏱ credit-based since Nov 2026 (free key ≈ $1/day budget).
- ORCID Public API [V*] — https://info.orcid.org/documentation/features/public-api/

### GitHub
- REST rate limits [V] — https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api (5,000 req/h with token)
- GraphQL limits [V] — https://docs.github.com/en/graphql/overview/rate-limits-and-node-limits-for-the-graphql-api
- Events API [V] — https://docs.github.com/en/rest/activity/events — 300 events / 30 days, 30 s–6 h latency; use ETag (304s are free).
- REST best practices [V] — https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api

### X / Twitter and alternatives
- X API pricing [V] — https://docs.x.com/x-api/getting-started/pricing — ⏱ **pay-per-use only: $0.005/post read, $0.010/user lookup, 3M reads/month cap**; Basic/Pro legacy plans migrated mid-2026. Budget ≈ handles × posts/day × $0.005.
- X API rate limits [V] — https://docs.x.com/x-api/fundamentals/rate-limits
- Nitter [V] — https://github.com/zedeus/nitter, status https://status.d420.de/ — ⏱ C&D from X Aug 2026, few instances alive; **not production-grade**.
- TwitterAPI.io (third-party reseller) [V] — https://twitterapi.io/ — cheaper, but ToS/compliance risk for a regulated fund.
- Bluesky / AT Protocol, firehose, Jetstream [V] — https://docs.bsky.app/, https://docs.bsky.app/docs/advanced-guides/firehose, https://github.com/bluesky-social/jetstream — free real-time stream.

### Lab channels
- OpenAI News RSS [V] — https://openai.com/news/rss.xml
- Google DeepMind blog RSS [V] — https://deepmind.google/blog/rss.xml ; Google Research RSS [V] — https://research.google/blog/rss/
- Anthropic News / Research / Transparency Hub [V] — https://www.anthropic.com/news, https://www.anthropic.com/research, https://www.anthropic.com/transparency — ⏱ **no official RSS** (scrape HTML).
- Community RSS for feedless sites [V] — https://github.com/Olshansk/rss-feeds
- Meta AI blog [V] https://ai.meta.com/blog/ · Mistral [V] https://mistral.ai/news · xAI [V*] https://x.ai/news
- DeepMind model cards [V] — https://deepmind.google/models/model-cards/

### Hugging Face, Papers with Code, YouTube, OpenReview
- HF Hub API, library, rate limits [V] — https://huggingface.co/docs/hub/api, https://huggingface.co/docs/huggingface_hub/index, https://huggingface.co/docs/hub/rate-limits
- HF Daily Papers [V] — https://huggingface.co/papers, docs https://huggingface.co/docs/hub/en/paper-pages, JSON https://huggingface.co/api/daily_papers (undocumented)
- Papers with Code ⏱ **shut down Jul 2025**, redirects to https://huggingface.co/papers/trending; archive https://github.com/paperswithcode/paperswithcode-data [V]
- YouTube Data API [V] — https://developers.google.com/youtube/v3/getting-started, quota https://developers.google.com/youtube/v3/determine_quota_cost — ⏱ 10k units/day; use playlistItems, not search (100 calls/day bucket).
- OpenReview API v2 [V] — https://docs.openreview.net/getting-started/using-the-api, https://github.com/openreview/openreview-py — acceptance/oral status as quality ground truth.
- SEC EDGAR APIs [V*] — https://www.sec.gov/search-filings/edgar-application-programming-interfaces — hyperscaler capex, supplier mentions.

## B. Entity resolution and author disambiguation
- Splink (Fellegi-Sunter, DuckDB/Spark) [V] — https://github.com/moj-analytical-services/splink, theory https://moj-analytical-services.github.io/splink/topic_guides/theory/fellegi_sunter.html
- dedupe (active learning) [V] — https://github.com/dedupeio/dedupe
- S2AND: author name disambiguation benchmark (2021) [V] — https://arxiv.org/abs/2103.07534, https://github.com/allenai/S2AND
- OpenAlex author disambiguation [V] — https://help.openalex.org/hc/en-us/articles/24347048891543-Author-disambiguation — ⏱ IDs reissued Jul 2023.
- User Identity Linkage on Social Networks: survey (2024) [V] — https://arxiv.org/abs/2409.08966
- Design note: resolve with **self-declared links first** (personal site, GitHub `twitter_username`, ORCID, S2 page), probabilistic matching second.

## C. Signals: research impact, talent, events, finance
- Wang, Song & Barabási, Quantifying Long-Term Scientific Impact (Science 2013) [V*] — https://www.science.org/doi/10.1126/science.1237825
- Citation prediction with DNNs (2018) [V] — https://arxiv.org/abs/1809.04365
- Early indicators: predicting citations with altmetrics (2020) [V] — https://arxiv.org/abs/2012.13599 — social attention predicts impact.
- Hirsch h-index (PNAS 2005) [V*] — https://www.pnas.org/doi/10.1073/pnas.0507655102
- Science of Science (Science 2018) [V*] — https://www.science.org/doi/10.1126/science.aao0185
- Hot streaks in careers (Nature 2018) [V] — https://www.nature.com/articles/s41586-018-0315-8 — justifies recency weighting.
- Papers becoming less disruptive, CD index (Nature 2023) [V] — https://www.nature.com/articles/s41586-022-05543-x
- SignalFire State of Tech Talent 2025 [V] — https://www.signalfire.com/blog/signalfire-state-of-talent-report-2025 — ⏱ 2-yr retention: Anthropic ~80%, DeepMind 78%, OpenAI 67%, Meta 64%.
- MacroPolo Global AI Talent Tracker [V] — https://macropolo.org/interactive/digital-projects/the-global-ai-talent-tracker/
- Zeki AI talent data [V] — https://zekidata.com/
- Epoch AI: AI companies data [V] — https://epoch.ai/data/ai-companies
- Kleinberg, Bursty and Hierarchical Structure in Streams (2002) [V] — https://www.cs.cornell.edu/home/kleinber/bhs.pdf
- Petrović et al., Streaming First Story Detection (NAACL 2010) [V] — https://aclanthology.org/N10-1021/ — novelty/dedup.
- BERTopic [V] — https://arxiv.org/abs/2203.05794, https://github.com/MaartenGr/BERTopic
- Lopez-Lira & Tang, Can ChatGPT Forecast Stock Price Movements? [V] — https://arxiv.org/abs/2304.07619
- Kirtac & Germano, Sentiment trading with LLMs (2024) [V] — https://arxiv.org/abs/2412.19245
- ChatGPT in Systematic Investing (2025) [V] — https://arxiv.org/abs/2510.26228
- BloombergGPT [V] https://arxiv.org/abs/2303.17564 · FinGPT [V] https://arxiv.org/abs/2306.06031

## D. Extraction quality, hallucination control, evaluation
- Claude Structured Outputs [V] — https://docs.anthropic.com/en/docs/build-with-claude/structured-outputs
- Claude Citations (source-span grounding) [V] — https://docs.claude.com/en/docs/build-with-claude/citations
- OpenAI Structured Outputs [V] — https://platform.openai.com/docs/guides/structured-outputs
- Instructor [V] https://github.com/567-labs/instructor · Pydantic [V] https://docs.pydantic.dev/latest/ · Outlines [V] https://github.com/dottxt-ai/outlines
- ALCE: citation recall/precision (2023) [V] — https://arxiv.org/abs/2305.14627, https://github.com/princeton-nlp/ALCE
- Attributed QA / AIS (2022) [V] — https://arxiv.org/abs/2212.08037
- FActScore (atomic fact checking) [V] — https://arxiv.org/abs/2305.14251
- RAGAS [V] — https://arxiv.org/abs/2309.15217, https://docs.ragas.io/
- ARES (judges calibrated with small human set via PPI) [V] — https://arxiv.org/abs/2311.09476
- RAGTruth (span-level hallucination labels) [V] — https://arxiv.org/abs/2401.00396
- Judging LLM-as-a-Judge (MT-Bench) [V] — https://arxiv.org/abs/2306.05685
- G-Eval [V] — https://arxiv.org/abs/2303.16634
- Replacing Judges with Juries (PoLL) [V] — https://arxiv.org/abs/2404.18796
- Preference Leakage in LLM-as-judge [V] — https://arxiv.org/abs/2502.01534 — don't judge with the extractor's model family.
- Artstein & Poesio, Inter-Coder Agreement (2008) [V] — https://aclanthology.org/J08-4004/
- Metrics: Cohen's kappa [V] https://scikit-learn.org/stable/modules/generated/sklearn.metrics.cohen_kappa_score.html · Krippendorff's alpha [V] https://github.com/pln-fing-udelar/fast-krippendorff · NDCG [V] https://scikit-learn.org/stable/modules/generated/sklearn.metrics.ndcg_score.html
- HELM [V] — https://arxiv.org/abs/2211.09110

## E. Domain context: labs → compute → energy → equities
- State of AI Report 2025 [V] — https://www.stateof.ai/2025-report-launch ; 2026 edition at https://www.stateof.ai/
- Stanford AI Index 2025 [V] — https://hai.stanford.edu/ai-index/2025-ai-index-report ; 2026 [V] — https://hai.stanford.edu/ai-index/2026-ai-index-report
- Epoch AI data hub [V] — https://epoch.ai/data (models, ML hardware https://epoch.ai/data/machine-learning-hardware, data centers https://epoch.ai/data/ai-data-centers, trends https://epoch.ai/trends) — CC-BY, ground truth for compute claims.
- IEA Energy and AI (Apr 2025) [V*] — https://www.iea.org/reports/energy-and-ai — DC electricity ~945 TWh by 2030.
- SemiAnalysis [V] — https://semianalysis.com/, e.g. AI Datacenter Energy Dilemma https://newsletter.semianalysis.com/p/ai-datacenter-energy-dilemma-race
- **Gap:** no single public document maps lab events → supplier → ticker. That graph must be curated in-house (Epoch + IEA + SemiAnalysis + EDGAR + BIT holdings) — this is part of the system's value.
