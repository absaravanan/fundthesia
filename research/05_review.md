# Review of the research pack (00–04) and the architecture draft, with improved findings

Reviewed 2026-11-11. New facts were checked by web search today. Anything marked `[verify]` comes from secondary sources or from prior knowledge, and must be checked against the primary source before it goes into the design doc.

## Verdict
The pack is broad and mostly accurate. Its strongest parts:
- Source economics.
- The evaluation reading list.
- The asendia_jam patterns (raw-first ingestion, a deterministic verifier, as-of replay).
- The read of BIT's current debate. The October commentary's "signs of slowing growth at some frontier labs" is the right hook.

It has three blind spots, and they matter for how the case is graded (engineering, then "did it surface something we'd want to know", then domain):

1. **It missed the two biggest lab events of the window.**
   - Anthropic filed a public S-1 on 26 Oct 2026.
   - OpenAI reportedly missed its growth targets and cut its funding round.
   
   These are exactly the "slowing growth" debate the summary calls the killer use case.
2. **The sources it plans can't see that use case.** Blogs, arXiv, GitHub and X show research and releases. They do not show lab revenue, financing or compute commitments. Those live in SEC filings, partner filings, job boards, pricing pages and the press.
3. **The ticker map only runs one way.** It maps lab signals to infrastructure *beneficiaries*. It never maps capability jumps to *moat threats*. Two of BIT's top 10 holdings are AI-application names: Hinge Health and Navan.

Below: the gaps ranked, then corrections, then the improved findings.

---

## 1. Gaps, ranked by impact on the grade

| # | Gap | Why it matters | Fix |
|---|---|---|---|
| G1 | **Anthropic S-1 / IPO not mentioned anywhere** (filed 26 Oct 2026; Nasdaq "ANT"; roadshow reportedly from ~10 Nov) | "Most labs are private" no longer holds for the most important lab for BIT: AMZN and GOOGL are investors, and Beckers Bets #87 is literally "Anthropic's $2 Trillion IPO". The S-1 is a primary source that names compute obligations by counterparty. | Add EDGAR as a source. Make "Anthropic S-1 → compute obligations → AMZN/GOOGL/AVGO/neoclouds" a flagship insight. See §3.1. |
| G2 | **"Signs of slowing growth" is quoted but never identified** | Without knowing the event, nothing can be tested against it | WSJ reports OpenAI missed revenue and user targets. FT (30 Oct) reports the round was cut ~$10B to ~$20B at $1.25T, with ~$11B committed (WSJ, via Dealroom). It followed a chip sell-off in early October. Use these as the as-of replay targets. |
| G3 | **Source plan can't observe lab growth or financing** | The use case the summary calls the killer one would be served by sources that never carry it | Add financial-primary and structured sources (§3.3): EDGAR, lab job boards (Greenhouse API), API pricing pages and changelogs, OpenRouter models/rankings, GDELT/Google News for corroboration and lead time. |
| G4 | **Downside / moat-threat channel missing** | A capability jump can threaten a holding’s moat. The exposure map is all upside for infrastructure. | Add disruption themes (§3.2): vertical agent launches → HNGE, Navan, software. Efficiency breakthroughs → GPU names *negative*. Label every mapping with a direction. |
| G5 | **No ground-truth event set exists yet** | The eval plan relies on "recall of known major events", but no list exists. That is the single most checkable proof the system works. | A seed calibration set of 12 events with known market reactions (§3.4), plus the 2026 window events (§3.1). |
| G6 | **Scoring plan is statistically thin** | A logistic model on ~300 labels with ~5% "material" leaves ~15 positives for 8 features, which overfits. Independent ratings are unavailable. | §3.5: ≤4 features, regularised, bootstrap CIs. Use proxy labels (abnormal returns, adoption velocity) for validation. Use a two-family LLM jury as the second rater and report its kappa with you honestly. |
| G7 | **X cost understated for backfill** | At $0.005/read, 20 accounts × ~5–10 posts/day costs ~$15–30/mo steady state, but a 90-day backfill costs **$45–90**. That alone breaks €100. | No X backfill. Use `exclude=replies,retweets`, a hard credit cap, and backfill from lab blogs, arXiv and EDGAR instead. |
| G8 | **arXiv/GitHub are weak for the labs that matter most** | OpenAI and Anthropic publish few arXiv papers and keep most code private. "Layer below = arXiv first/last authors" will over-represent DeepMind/Meta and under-represent OpenAI/Anthropic. | Seed the layer below from system-card / model-card contributor lists and lab engineering blogs as well, and say this bias out loud in the doc. |
| G9 | **Register misses labs tied to holdings** | AMZN (#1, 9.4%), MSFT and GOOGL are held, but their *own* labs are absent. Chinese open-model labs are absent too, which is the AI team's "cheaper open model" question and an export-control/semis signal. | Add Amazon AGI (Nova, Trainium), Microsoft AI (MAI), NVIDIA research (Nemotron, NVDA held), DeepSeek, Qwen, Moonshot, Zhipu, MiniMax, and AMI Labs (LeCun). |
| G10 | **Publishing raw data in the repo** | "Include real data" collides with X's developer terms (content redistribution) and with copyright on full blog text | Ship X post IDs plus derived insights and short quotes. Keep full text out of git, or behind a hydrate script. `[verify X developer agreement wording]` |

## 2. Corrections and inconsistencies
1. **"BIT Capital's book is an AI-infrastructure book"** (00, takeaway 1) is overstated. Hinge Health (5.2%) and Navan (4.6%) are AI *application* names. For them, a lab moving into health or travel agents is a moat question. Rephrase it as "mostly AI-infrastructure, with application names exposed to disruption".
2. **Citations vs structured output.** Claude's Citations feature returns a 400 when combined with `output_config.format` (structured outputs). So the design can't get native citations and schema-valid JSON from one call. The design's deterministic verbatim-quote check is therefore the right choice. Say so in the doc as a decision with a rejected alternative.
3. **OpenRouter routing has a cost.** Routing every call through OpenRouter means giving up Anthropic's Message Batches, which is 50% off and suits the 90-day backfill. Use a direct Anthropic client for batch jobs and keep OpenRouter for fallbacks and the judge from a different family. `[verify OpenRouter batch support]`
4. **The cost estimate (€30–45 LLM) has no derivation.** Current list prices: Haiku 5.5 $0.10/$0.50 per M tokens; Sonnet 5.5 $2/$10. A rough check with ~15k items over 90 days:
   - Triage at ~1.5k tokens per item is about **$2–3**.
   - Extraction of ~1k notable stories at ~6k in / 0.8k out is about **$20**, or **~$10 batched**.
   - The judge, digests and evals add maybe $10.
   
   **LLM spend is likely <$35; X is the budget risk** (G7). Put this in `cost_model.py` with sourced unit prices.
5. **X API facts.** Secondary sources conflict on the monthly read cap (2M vs 3M). Basic was force-migrated to pay-per-use on 1 Jun 2026, and Pro after 1 Sep 2026 (single source). The [V] tag is fine, but note the conflict.
6. **01: "Founder + team invested >10% of AUM"** has no source. Add one or drop it.
7. **Competitors (03)** is thorough, but most rows won't change a decision. For the design doc, compress it to the white-space table plus "ideas adopted". Rejected-alternative material belongs in the decisions section.
8. **Architecture risk (not research, but it affects grade #1).** Building on ather brings several problems:
   - It ships a private repo with RFQ/CAD code and an amd64-pinned image.
   - Reviewers must "clone → running in a few commands", likely on Apple Silicon.
   
   Before committing to P1–P7, decide one of two routes: a clean public extraction (frontier package plus only the platform pieces it uses), or an optional-extras build that runs on arm64. The platform upgrades are good for explai, but the grader sees only this repo.

## 3. Improved findings

### 3.1 Live events in the 90-day window (Aug–Nov 2026): replay targets and insight candidates
| Date | Event | Primary source | Mapped tickers (direction) |
|---|---|---|---|
| 2026-10-26 | **Anthropic files public S-1**: Nasdaq "ANT"; reported ~$417B compute obligations; 80% of H1 revenue ($13.1B) consumption-based, not contracted | [SEC S-1](https://www.sec.gov/Archives/edgar/data/0002130357/000162828026067168/anthropicpbc-sx1.htm), [Anthropic](https://www.anthropic.com/news/s1-sec) | AMZN, GOOGL (stakeholders and cloud, +); AVGO (TPUs, +); neoclouds (+ on demand, − on counterparty concentration risk) |
| 2026-11-02 / ~11-10 | S-1/A, price range reportedly $70–78 × 825M shares; marketing from ~10 Nov `[verify on EDGAR]` | [CNBC live](https://www.cnbc.com/2026/10/26/anthropic-ipo-live-updates-ai-s-1-filing.html) | Same; also a public comp for lab valuations |
| Oct 2026 | **OpenAI misses revenue/user-growth targets** (WSJ); CFO warns that slower growth strains compute contracts | [Yahoo/WSJ](https://finance.yahoo.com/markets/stocks/articles/openai-misses-revenue-user-growth-144605121.html) | ORCL, CRWV, MSFT, NVDA, AMD, AVGO (−); IREN and neoclouds (−). Matches BIT's October detractors. |
| 2026-10-30 | **OpenAI round cut ~$10B to ~$20B at $1.25T**; ~$11B committed; IPO planned early 2027 | FT via [Dealroom](https://dealroom.co/news/168544-openai-has-only-about-11b-committed-after-cutting-its-round-target-by-10/) | Same as above; financing-stress theme |
| early Oct 2026 | Chip sell-off, roughly $2T in chipmaker market value | [Political.org (secondary)](https://political.org/2026/10/30/openai-cuts-funding-target-by-10-billion-to-20-billion-as-tech-stocks-slide/) `[verify]` | SMH broadly; context for BIT's October performance |
| 2025-10 → 2026-09 | Anthropic compute commitments: ≥14.8 GW across deals (The Information estimate, up to $517B) | [Dealroom](https://dealroom.co/news/info-iclajk-how-anthropic-clinched-517-billion-in-compute-deals-in-11-months/) `[estimate]` | GOOGL/AVGO (TPU), AMZN (Trainium), MSFT/NVDA, neoclouds |
| Jul–Aug 2026 | OpenAI departures to startups: Miles Wang (AI drug discovery, ~$2B val. talks), Andrew Ho (RL datasets), Naomi Bashkansky (Conduit) | [TechCrunch](https://techcrunch.com/2026/07/14/openai-researcher-miles-wang-in-talks-to-launch-ai-drug-discovery-startup-valued-at-2b/), [AI Insider](https://theaiinsider.tech/2026/07/24/openai-researcher-miles-wang-departs-to-launch-ai-drug-discovery-startup/) | Talent-move detector test cases (mostly just *before* the window; use them for calibration) |

**Insight framing that serves both audiences:**
- **PM:** the two leading labs are diverging. Anthropic has disclosed large non-cancelable compute obligations against consumption revenue. OpenAI has missed its targets and scaled its raise back. For BIT, that means counterparty concentration risk for neoclouds (IREN), and the bull case for memory/TPU suppliers stays tied to Anthropic and Google.
- **AI team:** watch pricing and capacity. Price cuts, rate-limit changes and model deprecations are how lab financial pressure shows up in Aion's per-task routing.

### 3.2 Exposure map with direction (additions to 01's table)
| Mechanism | Tickers | Direction |
|---|---|---|
| Lab commits compute to a named provider | ORCL, CRWV, NBIS, IREN, (AMZN, MSFT, GOOGL) | + provider; concentration risk on the lab's growth |
| Custom silicon (TPU/Trainium/OpenAI chip) | AVGO, MRVL, GOOGL, AMZN; NVDA (−) | Share shift away from GPUs |
| Training-efficiency breakthrough (DeepSeek-type) | NVDA, AMD, TSM, LITE (−, short term); MU/SK Hynix (mixed) | Negative for capex-sensitive names |
| Long context / agents / inference mix | MU, SK Hynix, Samsung, SIMO (+) | Memory and storage up |
| Cluster / interconnect scale | LITE, ANET, (COHR) (+) | Optical up |
| DC power deals | VRT, CEG, VST, BE (+) | Power up |
| **Lab launches vertical agents (health, travel, legal, finance)** | **HNGE, Navan**, horizontal SaaS (−); data vendors (−) | **Moat threat to application holdings** |
| Safety incident / regulation | CRWD, RBRK (+); the lab (−) | Security up |

### 3.3 Sources to add (all free unless noted)
| Source | Why | Access |
|---|---|---|
| **SEC EDGAR**: full-text search plus filings for Anthropic (CIK 2130357), CRWV, ORCL, IREN, NBIS, MSFT, AMZN, GOOGL | The only primary source for lab financials and compute contracts; partner 8-Ks name labs | Free; 10 req/s; declared User-Agent |
| **Lab job boards**: Greenhouse `boards-api.greenhouse.io/v1/boards/anthropic/jobs` (confirmed); OpenAI on Ashby `[verify]` | Strategy shifts (chip design, robotics, DC energy, new geographies); hiring-velocity proxy for growth | Free JSON; snapshot daily and diff |
| **API pricing pages + changelogs / release notes** (Anthropic, OpenAI, Google) | AI-team signals: price cuts, deprecations, new endpoints; also financial pressure | Crawl and diff |
| **OpenRouter `/api/v1/models` + rankings** | New models with prices in one feed; token share as an adoption/growth proxy | Free |
| **Artificial Analysis / LMArena** | Capability-jump confirmation for "cheaper or better model" | Free tier / scrape `[verify ToS]` |
| **GDELT DOC API or Google News RSS** | Corroboration, and the *first mainstream coverage* timestamp needed for the lead-time metric | Free |
| **Hacker News Algolia API** | Attention velocity for technical items | Free |
| **Daily prices** (Stooq / yfinance) | Event-study validation (§3.5) | Free (yfinance is unofficial) |

Drop or deprioritise:
- **Bluesky**: low adoption among frontier-lab staff. Keep it as a stretch goal.
- **YouTube transcripts**: high effort, low marginal signal within 3 months.

### 3.4 Calibration event set: historical, with known reactions (prior knowledge, all `[verify]`)
Use it to tune the triage and materiality thresholds and the exposure map *before* the window. Then report the window events (§3.1) as the held-out test.

| Date | Event | Observed reaction |
|---|---|---|
| 2025-01-27 | DeepSeek-R1 / V3 efficiency | NVDA ≈ −17% in a day; broad semis down |
| 2025-09-10 | Oracle RPO jump on OpenAI contract | ORCL ≈ +36% |
| 2025-09-22 | NVIDIA–OpenAI LOI, up to 10 GW / $100B | NVDA up |
| 2025-10-01 | OpenAI Stargate LOIs with Samsung and SK Hynix (memory wafers) | Samsung and SK Hynix sharply up |
| 2025-10-06 | OpenAI–AMD 6 GW plus warrants | AMD ≈ +24% |
| 2025-10-13 | OpenAI–Broadcom 10 GW custom accelerators | AVGO ≈ +10% |
| 2025-10-23 | Anthropic–Google, up to 1M TPUs | GOOGL up |
| 2025-11-03 | **IREN–Microsoft ~$9.7B GPU cloud contract** | **IREN sharply up** (BIT's #2 holding) |
| 2025-11-03 | OpenAI–AWS $38B | AMZN up |
| late Nov 2025 | Gemini 3; reports of Meta in talks to use TPUs | GOOGL up, NVDA down |
| Nov 2025 | Yann LeCun leaves Meta to found AMI Labs | Talent-move test case |
| early Feb 2026 | Anthropic Cowork plugins (legal and others) | Software and data-vendor sell-off: the moat-threat case |

### 3.5 Revised ground-truth and scoring plan
The aim is lean and defensible.
- **Human gold set:** ~150 stories, stratified by source and type, not 300. Label them yourself.
  - Second rater: an LLM jury from two model families, neither of them the extractor.
  - Report kappa between you and the jury, and say plainly that it is not two humans.
- **Insight score:** regularised logistic regression on ≤4 features:
  - source authority
  - corroboration count
  - novelty
  - exposure hit
  
  Report bootstrap CIs on precision@10 against two baselines: recency only, and engagement only. If the model doesn't beat the baselines, ship the simpler rule and say so. That is a credible result.
- **PM proxy validation (event study):** for events with a clean timestamp, measure the abnormal return of mapped tickers against SMH/QQQ over [0, +1] days. Use it only to *validate*, not to train, and accept that it is a noisy, confounded signal.
  - Check: do high-scored events show larger |AR| than low-scored ones?
  - Check: does the direction match the exposure map's sign?
- **AI-team proxy:** adoption 2–4 weeks later (GitHub stars, HF downloads, OpenRouter token share) for items the system marked "adopt/trial".
- **Lead time:** first ingest timestamp vs the first GDELT/mainstream article. This is also the strongest story for the design doc.
- **Contributor score:** validate it against system-card / model-card contributor lists ("was this person a core contributor to a release in the window?"). The original plan, "later led major releases", can't resolve within 3 months.

### 3.6 Register additions (G9) and "who is key"
- **Labs:** add Amazon AGI, Microsoft AI, NVIDIA research, DeepSeek, Qwen (Alibaba), Moonshot, Zhipu, MiniMax, and AMI Labs.
- **Spinouts:** add those found in this check: Miles Wang's drug-discovery company, Core Automation (Jerry Tworek), and Mirendil (Behnam Neyshabur, single source `[verify]`).
- **Key-person rule:** state it as a testable rule. Example: union of
  - (a) founders and research leads,
  - (b) core contributors on the last 2 system/model cards,
  - (c) top-decile recent output (papers, repos) within the lab,
  - (d) anyone who left in the last 12 months.
  
  Then report coverage: what share of window events involved a registered person.

## 4. Edits to make in ARCHITECTURE.md
1. Ingest table: add EDGAR, job boards, pricing/changelog diffs and OpenRouter models. Remove the X backfill; demote Bluesky and YouTube.
2. §4.4 Scoring: replace it with §3.5 (fewer features, proxy validation, honest second rater).
3. §6 Models: add "Anthropic direct with Batches for the backfill; OpenRouter for fallbacks and the judge". Note that Citations and structured outputs can't be combined, so verbatim matching stays.
4. Exposure map: add a direction field and the disruption themes (§3.2).
5. §10: add the decision on repo shape for reviewers (a clean extraction vs ather plus extras), and treat it as blocking.
6. Eval §8: use §3.4 as calibration and §3.1 as the held-out test.

## 5. Still to verify (primary sources)
- Anthropic S-1/A: price range, share count, and the compute-obligation table by counterparty (EDGAR).
- The FT and WSJ originals on OpenAI's round and its missed targets.
- X developer agreement: redistribution rules, and the monthly read cap on docs.x.com.
- Whether OpenAI uses Ashby; Artificial Analysis and LMArena terms.
- Every row in §3.4 (dates and moves come from memory).

Sources checked today: [SEC S-1](https://www.sec.gov/Archives/edgar/data/0002130357/000162828026067168/anthropicpbc-sx1.htm) · [Anthropic S-1 post](https://www.anthropic.com/news/s1-sec) · [CNBC](https://www.cnbc.com/2026/10/26/anthropic-ipo-live-updates-ai-s-1-filing.html) · [Yahoo/WSJ OpenAI targets](https://finance.yahoo.com/markets/stocks/articles/openai-misses-revenue-user-growth-144605121.html) · [Dealroom OpenAI round](https://dealroom.co/news/168544-openai-has-only-about-11b-committed-after-cutting-its-round-target-by-10/) · [Dealroom Anthropic compute](https://dealroom.co/news/info-iclajk-how-anthropic-clinched-517-billion-in-compute-deals-in-11-months/) · [TechCrunch Miles Wang](https://techcrunch.com/2026/07/14/openai-researcher-miles-wang-in-talks-to-launch-ai-drug-discovery-startup-valued-at-2b/) · [Greenhouse Anthropic board](https://job-boards.greenhouse.io/anthropic/jobs/4936029008) · [X API pricing (secondary)](https://opentweet.io/x-api-pricing)
