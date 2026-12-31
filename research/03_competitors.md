# Competitors and existing solutions

Compiled 2026-11-11. `[V]` = confirmed in a primary/search source this session; `[U]` = prior knowledge or single secondary source. Most pricing is unpublished; estimates labelled.

## 1. AI financial-research platforms (company/document-centric)
| Product | What it does | Gap vs. our case |
|---|---|---|
| **AlphaSense + Tegus** — https://www.alphasense.com | Gen-AI search over broker research, filings, transcripts, expert calls; bought Tegus (~$930M, closed Jul 2024) [V]; ~$18K/seat `[U]` | No people/arXiv/GitHub/X tracking, no capability model |
| **Bloomberg Terminal AI** — https://www.bloomberg.com/professional | News summaries, Document Search & Analysis, ASKB agent [V] | Only what Bloomberg ingests; talent moves after the press |
| **Hebbia Matrix** — https://www.hebbia.com | Agent grid over doc sets; $130M raise at $700M (Jul 2024) [V] | BYO docs, no live monitoring |
| **Rogo** — https://rogo.ai | AI analyst for banks/funds `[U]` | Banking workflows |
| **Brightwave**, **Fintool** — https://www.brightwave.io, https://fintool.com | Cited research reports over filings/transcripts `[U]` | Company-centric |
| **Daloopa** — https://daloopa.com | Fundamentals data; hosted MCP server, Claude integration [V] | Building block for capability→revenue mapping |
| **Visible Alpha**, **Koyfin**, **Quartr**, **Perplexity Finance** | Consensus models, low-cost terminal, IR transcripts API, free AI finance search [V/U] | No lab signal; Quartr useful for "lab demand" mentions on NVDA/TSM calls |

## 2. Talent and private-market signal platforms
| Product | What it does | Gap |
|---|---|---|
| **Harmonic.ai** — https://harmonic.ai | Company/people graph, stealth-founder detection, Scout NL agent [V] | No research-output layer, VC-oriented |
| **Specter** — https://www.tryspecter.com | 1,000+ talent signals/day, `signal_score` 1–10, `out_of_stealth_advantage` [V, vendor] | No papers/models, no tickers |
| **Zeki** — https://zekidata.com | Scores elite AI researchers on 50+ variables; State of AI Talent report [V] | Reports, not real-time alerts; no ticker mapping |
| **SignalFire Beacon** — https://signalfire.com/blog/signalfire-beacon-ai | Fund-internal talent graph (650M people) [V] | Internal to SignalFire |
| **Revelio Labs** — https://www.reveliolabs.com | Workforce data for hedge funds, AI Labor Market Tracker [V] | Aggregate, not top-5,000 researchers individually |
| **Live Data Technologies**, **Aura**, **Crustdata**, **Thinknum** | Job-change feeds, workforce analytics, stealth detection, job-post alt data [V/U] | Components, not intelligence |
| **PitchBook / Crunchbase / CB Insights / Dealroom / Tracxn** | Private-market databases | Lagging, round-based |
| **LinkedIn Talent Insights**, **Affinity** | Aggregate HR flows; VC relationship CRM | Licence limits; not signal sources |

## 3. AI-research tracking tools
| Product | What it does | Gap |
|---|---|---|
| **Emergent Mind** — https://www.emergentmind.com | Trending arXiv + X/Reddit/GitHub buzz, summaries, API [V] | Closest "paper + social" precedent; no labs/people/finance |
| **Hugging Face Papers** — https://huggingface.co/papers | Daily/Trending papers; absorbed Papers with Code (Jul 2025) [V] | No scoring for investors |
| **alphaXiv** — https://www.alphaxiv.org | Discussion layer on arXiv [V] | Reading tool |
| **Scholar Inbox** — https://www.scholar-inbox.com | Personalised arXiv recommender with rating-based active learning [V] | Single-user research discovery |
| **Zeta Alpha** — https://www.zeta-alpha.com | Ex research-discovery, now enterprise RAG; "Trends in AI" [V] | Pivoted away |
| **Semantic Scholar feeds**, **Connected Papers**, **Research Rabbit**, **Elicit**, **Scite** | Feeds, citation graphs, lit review `[U]` | Not monitoring |
| **arxiv-sanity-lite** — https://github.com/karpathy/arxiv-sanity-lite | TF-IDF+SVM recommender (dormant since 2023) [V] | Baseline only |
| **Epoch AI** — https://epoch.ai/data | 3,000+ models DB, compute/hardware hubs, CC-BY [V] | Data, not alerts — use as ground truth |
| **Artificial Analysis**, **LMArena** (raised $150M at $1.7B, Jan 2026) [V] | Model benchmarks, Elo rankings | Capability signal inputs |
| lifearchitect.ai, llm-stats.com | Manual model release lists `[U]` | No alerting/attribution |

## 4. Human analysts and newsletters (the "incumbent" for this signal)
| Source | Angle | Note |
|---|---|---|
| **SemiAnalysis** — https://semianalysis.com | Semis, datacenters, lab compute, power | Bar for the PM output; slow, expensive |
| **The Information** — https://www.theinformation.com | Lab finance/talent scoops | Ingest it, don't compete |
| **AI News (smol.ai)** — https://news.smol.ai | **Automated** daily digest of X/Discord/Reddit, now part of Latent Space [V] | Proof automated digests work for technical readers |
| Import AI, Interconnects, Latent Space, Zvi, Stratechery, Exponential View, Ben's Bites, TLDR AI | Commentary/curation | Strong for the AI-team framing; single-author, unscored |
| **State of AI Report** — https://www.stateof.ai | Annual benchmark | Calibration source |

Shared gap: none are entity-structured, scored, personalised to holdings, or ticker-mapped.

## 5. Open-source building blocks (GitHub stats 2026-11-11)
| Repo | Stars | Use |
|---|---|---|
| assafelovic/gpt-researcher | 30.6K | Cited deep-dive reports on an alert |
| stanford-oval/storm (Co-STORM) | 31.9K | Multi-perspective cited reports |
| OpenBB | 75.3K | Market-data connector layer |
| AI4Finance FinGPT / FinRobot | 21.6K / 8.4K | Financial LLMs, multi-agent equity research |
| TauricResearch/TradingAgents, virattt/ai-hedge-fund | 122K / 64.6K | Multi-agent "fund team" demos |
| **Feedly Leo** — https://feedly.com | commercial | Trainable AI topic filters over RSS; Market Intelligence ~$14–19K/yr [V, conflicting] |
| Particle, Ground News | commercial | Multi-source story clustering pattern |

## 6. Fund-internal precedents
- **Bridgewater AIA Labs**: ~$2B ML-driven fund (Jul 2024), uses OpenAI/Anthropic/Perplexity models [V].
- **Man Group AlphaGPT**: agentic quant research with an **evaluator agent** applying human criteria (Bloomberg, Jul 2025) [V].
- **Balyasny BAMChatGPT**: deep-research agents and scheduled workflows (OpenAI case study, Mar 2026) [V].
- **Two Sigma / Wellington**: LLMs replacing keyword rules to track **executive departures** [V], the same idea as our talent-move detection.
- **SignalFire Beacon** (above), **Theory Ventures** (AI-native VC), **Coatue East Meets West** (a hand-built version of our PM output) [V].

## Comparison (● strong ◐ partial ○ none)
| Product | Lab/person tracking | Entity resolution | Ticker mapping | Tech-adoption framing | Alerting | Citations |
|---|---|---|---|---|---|---|
| AlphaSense/Tegus | ○ | ◐ | ● | ○ | ● | ● |
| Bloomberg AI | ○ | ◐ | ● | ○ | ● | ● |
| Hebbia | ○ | ○ | ◐ | ○ | ○ | ● |
| Harmonic | ◐ | ● | ○ | ○ | ● | ◐ |
| Specter | ◐ | ● | ○ | ○ | ● | ◐ |
| Zeki | ● | ● | ○ | ○ | ◐ | ◐ |
| Revelio Labs | ◐ | ● | ● | ○ | ◐ | ◐ |
| Feedly Leo | ◐ | ○ | ○ | ○ | ● | ● |
| Emergent Mind / HF Papers | ◐ | ◐ | ○ | ◐ | ◐ | ● |
| Epoch / Artificial Analysis | ◐ | ◐ | ○ | ● | ○ | ● |
| AI News (smol.ai) | ◐ | ○ | ○ | ● | ◐ | ◐ |
| SemiAnalysis (human) | ● | ◐ | ● | ◐ | ○ | ◐ |

## White space our system should own
1. **One graph from person to lab to model to capability to ticker.** Talent tools stop at the person, finance tools at the company, and research tools at the paper.
2. **Talent moves read as capability signals.** For example, an inference-kernel lead leaves for a stealth startup, which points to custom silicon and is relevant to AVGO/MRVL/TSM. Vendors only report *who moved*.
3. **Capability shifts read from primary sources.** Model-card diffs, eval jumps cross-checked with Epoch, Artificial Analysis and LMArena, repo velocity, and lab job posts.
4. **One evidence base, two framings.** PMs get thesis, tickers, direction and confidence; the AI team gets adopt / trial / ignore, cost and licence.
5. **Novelty compared with consensus.** Alert on lead time before the signal reaches mainstream coverage (like Specter's `out_of_stealth_advantage`).
6. **Auditability for a regulated fund.** Every claim cited, and every alert reproducible as of its timestamp.

## Ideas worth borrowing
- Specter: signal score plus a lead-time-vs-public metric. The lead-time metric also works as an eval metric.
- Harmonic Scout / Feedly Leo: watch rules in natural language, plus thumbs-up/down feedback.
- Scholar Inbox / arxiv-sanity: a lightweight relevance model per user, learned from their ratings.
- Emergent Mind: paper plus social discussion, giving attention velocity.
- AI News (smol.ai): hierarchical summarisation into one digest with drill-down.
- Man Group AlphaGPT: an evaluator/critic agent that gates what reaches PMs.
- Two Sigma: LLM classification, not keywords, for departures.
- Particle / Ground News: one story card per event, showing where sources agree and disagree.
- Epoch AI: CC-BY ground truth for compute and capability claims.
- Daloopa MCP / Quartr: buy the financial-data leg and build the lab and talent graph.
- STORM / GPT-Researcher: on-demand cited deep dives from an alert.
