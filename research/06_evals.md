# How investment funds evaluate signals and research tools — and what it means for our evals (2026-11-12)

This fills the gap in 00–05. Those files cover **LLM extraction quality** (ALCE, FActScore, judges, kappa). They did not cover how a fund judges whether a signal or research tool is *worth anything*, or the LLM-specific trap that undermines our replay. Tags: [V] = verified against the primary page or abstract; [S] = secondary source only; [K] = my own knowledge, not checked in this pass.

## 45-second summary
- Funds judge information in **three different ways**, depending on what the thing is:
  1. **Quant signals:** IC by horizon, quantile spreads, decay, turnover, net-of-cost information ratio, and a high multiple-testing bar.
  2. **Event-driven / discretionary research:** event studies (abnormal return around the news). The classic question is "do analyst recommendation *changes* move prices?" (Womack 1996).
  3. **Research copilots:** task accuracy on analyst workflows, cost of verifying the output, adoption. Public evidence here is weak and mostly vendor claims.
- **Our system is type 2 and 3, not type 1.** It produces ~dozens of material events over 90 days, not a daily cross-sectional score. So IC/Sharpe/backtests are the wrong headline. They would be statistically empty, and claiming them would hurt credibility with a fund's AI team. Event studies plus research-tool metrics are the right frame.
- **The biggest risk to our eval is LLM memorization.** Models recall pre-cutoff market reactions. Prompting them to "pretend it's date X" does not stop this, and nor does masking names (Lopez-Lira, Tang & Zhu 2025). Our 2025 calibration events are pre-cutoff for the models we use. **Only post-cutoff events can be headline evidence.**

## 1. Quant signal evaluation (how a systematic desk would judge a signal)
Standard practice, as in an Alphalens tear sheet:
- **IC / rank IC** between the signal and forward returns, at several horizons (1, 5, 21, 63 days). Report mean IC, IC t-stat and IC by sector. [S]
- **Quantile (decile) spreads:** returns should rise monotonically from bottom to top quantile. [S]
- **Decay:** fit IC against horizon and report a half-life. A shortening half-life over time signals crowding. Use non-overlapping returns, or overlapping returns adjusted for autocorrelation, to avoid inflated estimates. [S]
- **Turnover and costs:** turnover is read next to IC. Then a cost break-even and capacity estimate. Alphalens figures are gross of costs. [S]
- **Fundamental law:** IR ≈ IC × √breadth (Grinold 1989; Grinold & Kahn). A low-breadth signal (few independent bets a year) needs a very high IC to matter. [K]
- **Multiple testing:** with many signals tried, a t-stat of 2 is not enough. Harvey, Liu & Zhu (RFS 2016) argue new factors need t > 3.0. [V] Deflated Sharpe Ratio (Bailey & López de Prado 2014) corrects for selection bias and non-normal returns [V]; Probability of Backtest Overfitting via CSCV (Bailey et al. 2017). [V]
- **Practitioner view:** BlackRock evaluates each alt-data signal by its standalone IR and monitors live decay. Many alternative datasets have no alpha at all. [S]

**Why this mostly doesn't apply to us:** breadth. Over 90 days we expect perhaps 20–60 PM-material events across ~25 tickers. That is far too few independent observations for an IC or Sharpe estimate to clear t > 3. We should say so explicitly in the doc. That is the kind of judgement a fund's AI team will check for.

## 2. Event-driven evaluation (the right frame for us)
- **Event study (MacKinlay 1997):** abnormal return = actual − expected, from a market or benchmark model fitted on an **estimation window that does not overlap the event window**. Report AR and CAR over short windows. [S]
- **Small samples:** the classic t-test assumes normal returns, which fails for single stocks around news. With few events, use **non-parametric tests**: sign test, generalised rank test, or a **permutation test** that draws random non-event days for the same ticker. [S]
- **Precedent for evaluating research by price reaction:** Womack (JF 1996) showed that *changes* in analyst recommendations carry information. The price reaction keeps drifting for about one month after buys and about six months after sells, while recommendation *levels* carry little. [V for paper and abstract; S for the drift details] That maps directly to us: an alert is a "recommendation change" about an exposure.
- **Confounders:** earnings dates, index rebalances and macro days. Drop or flag events within ±1 day of the ticker's earnings. [K]
- **Direction as well as magnitude:** test whether sign(AR) matches the exposure map's sign (hit rate), not only whether |AR| is larger for high-scored events.

## 3. Research copilot evaluation (the other half of our product)
- **Task-accuracy benchmarks:**
  - FinanceBench: open-book QA over filings. Retrieval is the bottleneck; accuracy drops sharply with a shared vector store. [S]
  - FBBench: rubric-scored, analyst-written research tasks. [S]
  - Vals Finance Agent: entry-level analyst tasks. [S]
  - PortBench: portfolio-management workflows. [S]
- **Verification cost matters more than raw accuracy.** The FinanceQA authors argue that 80% accuracy has little value if a human must re-check everything. [S] Our verbatim-quote check and citations exist to cut verification cost, so we should *measure* it: seconds to verify an alert with the citation, compared with without it.
- **Adoption evidence is weak.** Industry surveys (AIMA 2025, Mercer 2026) report usage but not hours saved. Time-saved figures are mostly vendor marketing. Balyasny's in-house research engine is the most concrete public case. [S] → We should not claim time savings we did not measure.
- **Workflow metrics that funds do track:** alert precision as judged by the PM (kept vs dismissed), lead time over mainstream coverage, and coverage of events the PM already knew about. The last is recall against "what would have embarrassed us to miss". [K]

## 4. LLM-specific: look-ahead bias and memorization
- **Lopez-Lira, Tang & Zhu, "The Memorization Problem" (2025):**
  - LLMs recall exact pre-cutoff economic values.
  - Instructions to respect a historical date don't prevent recall.
  - Masking fails because models reconstruct entities and dates from context.
  - Small post-cutoff samples can't separate skill from memorization.
  
  arXiv 2504.14765 [V]
- **Glasserman & Lin (2023):** anonymise company names in headlines and compare with the original. This separates look-ahead bias from a "distraction effect" (general company knowledge skewing judgement). In their in-sample tests, the anonymised version did *better*. arXiv 2309.17322 [V]
- **Lopez-Lira & Tang, "Can ChatGPT Forecast Stock Price Movements?":**
  - LLM headline scores predict next-day returns.
  - The effect is stronger for small caps and negative news.
  - It shrinks as LLM adoption rises.
  
  arXiv 2304.07619 [V] This is evidence that the signal is real but competed away. Our edge has to be **coverage and lead time** (primary sources, people moves), not sentiment scoring.
- **Benchmarks and fixes:**
  - Look-Ahead-Bench (arXiv 2601.13770) measures the bias in point-in-time workflows. [S]
  - Chronologically consistent models: ChronoBERT/ChronoGPT (He, Lv, Manela & Wu) [S]; DatedGPT, with yearly cutoffs (arXiv 2603.11838) [S]. These are not practical within our budget, but worth naming as the rigorous option.

**What this does to our plan (ARCHITECTURE §8):**
1. The **calibration set (05 §3.4, 2025–early 2026) is pre-cutoff** for Haiku/Sonnet 5.5 and the jury models. Triage will "know" DeepSeek-R1 was material. It is fine for tuning thresholds and the exposure map. It is **not** evidence of skill. Report it as "calibration", never as accuracy.
2. The **held-out set must be after every pipeline model's stated training cutoff.** Check each model card and record the cutoffs in config. The Oct 2026 window events (Anthropic S-1, OpenAI growth miss) are the likely headline set; confirm the dates.
3. **Anonymisation ablation** (Glasserman–Lin style): re-run triage and scoring on the gold set with lab, person and ticker names replaced by placeholders. If materiality scores barely move, the model is reading the text. If they collapse, it is leaning on prior knowledge of the entity. Cost: one extra triage pass, about $1–3.
4. **Recall probe:** ask each model, with no context, about each held-out event. If it knows the outcome, that event moves from held-out to calibration.

## 5. Supporting metrics we hadn't covered
- **Entity resolution (people ↔ handles ↔ authors):** report **pairwise F1 and B³ F1** together. Pairwise F1 favours large clusters and ignores singletons; B³ scores each mention. No single metric is standard (S2AND, arXiv 2103.07534 [V]; Kim 2019 [S]). Use a ~100-person hand-checked sample.
- **Eval tooling:**
  - Inspect (UK AISI): research-grade, Python-first, weak on product dashboards.
  - promptfoo: CLI/YAML, CI regression, red-teaming.
  - Braintrust: hosted dashboards.
  
  [S] Decision: keep ather's `services/evals.py` as the runner, since it already stores runs. Optionally add a promptfoo YAML for the prompt-regression CI, because reviewers recognise it. Don't adopt a hosted platform: it costs money and adds an external dependency for reviewers.

## 6. Proposed eval stack for the design doc (summary)
| Layer | Question | Metric | Evidence status |
|---|---|---|---|
| Extraction | Is each insight true and cited? | Quote-verification rate, ALCE citation precision, field precision | Strong (gold set) |
| Triage/score | Does it rank what matters first? | NDCG@10 and P@10 per audience vs recency and engagement baselines; kappa me ↔ jury | Moderate (150 labels) |
| Recall | Do we catch what we must not miss? | Recall of held-out **post-cutoff** events in an as-of replay; lead time vs first GDELT/mainstream article | Headline result |
| Market relevance (PM) | Do high-scored events move mapped tickers? | Event study: CAR[0,+1] vs SMH/QQQ, **permutation test**, sign hit-rate vs exposure map | Directional only (small N); say so |
| Adoption (AI team) | Do "adopt/trial" items get adopted? | Stars, HF downloads, OpenRouter share at +2–4 weeks | Directional only |
| Usefulness | Is it cheap to trust? | Alerts per week, % kept, seconds to verify with vs without citation | Self-measured, n=1 |
| Contamination | Is the model reading or remembering? | Anonymisation ablation Δ; recall probe per held-out event | New |
| Entities | Are people correctly linked? | Pairwise F1 + B³ F1 | New |

**Explicitly not claimed:** IC, Sharpe, backtested P&L or time saved. State why: breadth is too low, the window is too short, and there is only one user.

## 7. How BIT Capital itself evaluates (primary sources: bitcap.com, read 2026-11-12)
I read the investment-approach page, the team page and the news index: 313 posts since 2019, covering press, ~90 podcasts with full German transcripts, research memos and quarterlies. I also read the 6 Nov 2026 "Aktuelle Information" PDF page. Citywire's Bielsa interview (9 Sep 2026) was behind a CAPTCHA, so only BIT's summary of it was read.

**Their yardsticks, as they describe them:**
1. **"Our data vs market expectations"**: this is the core test. Beckers: after 5–10 pages of pre-research, "we compare the market's expectations with our data", where the sell side is often wrong. Decision in 1–3 weeks. (Beckers Bets, May 2024)
   - The investment-approach page shows **KPI forecasts plotted against consensus and the reported figure** for each core position. The forecast models "anticipate quarterly results before publication".
   - The Duolingo case (Jul 2024): app-usage models flagged "no strong beat" for Q2. The fund exited from ~10% exposure before a −30% move and re-entered when the data improved.
   - **So their unit of evaluation is the surprise: forecast minus consensus, compared with actual minus consensus.**
2. **Alpha vs named benchmarks:**
   - Beckers: "if you don't generate alpha persistently, be honest, active management makes no sense". He claims ~15% alpha p.a. over 5–6 years.
   - Fund updates compare quarterly returns with the **Nasdaq 100 and the iShares Semiconductor ETF (SOXX)**, plus 1- and 5-year windows.
3. **Thesis review after the fact:** the Nov 2026 update opens with "Rückblick auf unsere These" (a look back at our thesis).
   - It scores the March 2026 call ("Beides geht nicht", "you can't have both") against what happened: SOXX +97.2% vs NDX +29.1% in Q2; software split into resilient names and easily replicable SaaS.
   - It then states the new thesis.
   - So they grade their own calls in writing, and an alert system should be gradable the same way.
4. **Valuation-model hurdle:**
   - The expected annual return in their valuation models is 20–30% across the universe.
   - About 10% would be "a clear warning sign" (Nov 2025 podcast).
5. **Risk process:**
   - Devil's Advocate sessions for positions above 5% NAV: the lead analyst defends the thesis, while a challenger and co-challenger argue the bear case.
   - An independent Risk Committee reviews VaR, liquidity and stress tests monthly.
   - A five-factor risk model.
   - Positions are "adjusted or closed if expectations, the data situation, or valuation deteriorate".
6. **AI stack and how they talk about AI value:**
   - Scale: 80 TB/day raw data, 30+ AI processes, >500M tokens/month, "hundreds of near-real-time signals and insights per company", and ">75% of trades influenced" by the data infrastructure.
   - An agentic research system produces earnings memos and DCFs; "the final decision is made by a human".
   - About **15 agents monitor individual risk factors every morning** (Iran war, pandemics, …) (Apr 2026 podcast).
   - Their **"AI bill" multiplied within months**, so cost per useful output is a live concern.
   - Beckers also cites **prediction markets** for macro probabilities.
   - The site publishes **no LLM-quality metrics** (no accuracy, eval or hallucination numbers). Their stated measures of value are business outcomes: alpha, beats, avoided drawdowns. The AI-engineer posting asks for evals and LLMOps, so the internal bar exists but is not public.
7. **Org:**
   - Carlos Bielsa (Managing Partner and Chief AI Officer since Dec 2025; ex-ESA flight-dynamics engineer) is co-PM of Global Technology Leaders.
   - Marcel Oldenkott (Co-CIO) runs Systematic Strategies, Macro, Risk and Data Engineering, including the quant analysis of alternative data.

**What this changes for our evals:**
- **Speak their language first:**
  - Frame each PM alert as an *expectation delta*: what the market or consensus assumes, what the new evidence says, and which holding is affected.
  - Grade alerts the way they grade theses: a dated call, then a written review against what happened. This is a "thesis-review" table in the eval report: alert → stated implication → outcome at +5/+20 trading days.
- **Benchmarks:** use **QQQ/NDX and SOXX**, the ones their own fund updates use, as the event-study benchmarks (we had SMH; switch to SOXX).
- **Devil's-advocate field:** for alerts touching a position above 5% NAV (IREN, AMZN, MU, TSM, …), include the strongest counter-reading. Track whether it held up in the review.
- **Cost per kept alert** next to quality. Their AI bill is growing fast, so "$ per alert a PM kept" is a metric they will care about.
- **Fit with their morning risk agents:** the PM digest should be a morning, per-risk-factor format, so it slots into the workflow they already run.
- **New held-out events from their own Nov 2026 update** (post-cutoff; verify dates against primary sources):
  - The October 2026 AI-infrastructure sell-off on financing worries.
  - Reports that Anthropic's revenue growth slowed to about 45% QoQ in Q3, after more than 140% in Q2, plus the S-1 growth-deceleration risk factor.
  - OpenAI's round cut from $30B to $20B, at a target valuation reduced from $1.4T to $1.25T (FT, 30 Oct).
  - The 3 Nov midterms: Texas governor-elect proposes a data-centre moratorium. On 5 Nov, SOXX fell about 12% and NDX 6.4%.
  - IREN's 5 Nov results: expanded Anthropic contracts at ~$22M/MW with a 90% prepayment.
  - Nscale failing to deliver Microsoft capacity because power was not secured.
  - Hyperscaler bond issues: MSFT $25B, META $15B, GOOGL €6B.
  
  These are exactly the frontier-lab → financing → ticker chains our system claims to catch. **Recall and lead time on these, against BIT's own 6 Nov write-up, is the most persuasive single result we can show.**

## 8. Ground truth, backtest and proof plan
### 8.1 Where the ground truth comes from
| What we need to prove | Source | Cost |
|---|---|---|
| The event happened, and when | SEC EDGAR filings (S-1, 8-K, 10-Q) and full-text search; lab blogs and system cards with publish dates; arXiv v1 timestamps; GitHub release and HF upload timestamps (APIs) | free |
| When the world first knew (lead time) | **GDELT**: first article mentioning the event. The DOC API covers about 3 months, which fits our window `[verify]`. Also the first X post by the lab or researcher. | free |
| It mattered to the market (PM) | Daily prices from Stooq or yfinance for mapped tickers plus SOXX/QQQ, for the abnormal return around each event | free |
| **It mattered to BIT** | BIT's own publications: 313 news posts, ~90 podcast transcripts (full text on the German pages), quarterlies, the 6 Nov 2026 update. If BIT discussed an event, that is a label from the client; if it changed their positioning, that is a strong label. | free |
| It mattered to the AI team | Adoption 2–4 weeks later (GitHub stars, HF downloads, OpenRouter token share); Epoch AI notable-models data, Artificial Analysis, LMArena | free |
| People and talent moves | System-card contributor lists, press confirmations, arXiv affiliation changes | free |
| The extraction is correct | ~150 hand labels plus the two-family LLM jury as second rater | own time + ~$3 |

**"BIT-mentioned" label set:** run our own extractor over BIT's transcripts and updates, then hand-check the output. The result is a list of every lab, compute or financing event BIT discussed, each with the date they discussed it, a flag for whether they acted on it (positioning changed), and the affected tickers. We expect 50–100 events. Uses:
- materiality labels written by the client
- a test of agreement between our score and BIT's judgement (AUC / precision@k)
- a lead-time reference: our alert date vs BIT's publication date

Events dated before the model training cutoff stay in calibration (§4).

### 8.2 How to backtest: an as-of replay
1. **Point-in-time fields** on every item:
   - `published_at`: the source's own date
   - `first_seen_at`: when we ingested it
   - `available_at = coalesce(published_at, first_seen_at)`
   
   During a replay at time *t*, only items with `available_at ≤ t` are visible.
2. **Reconstruct changing pages** (pricing, job boards, model pages, changelogs) from **Wayback Machine CDX** snapshots. Page diffs then reflect what was visible at the time. Pages crawled today would leak the present.
3. **Simulated clock:** step through the window one day at a time. Each day, run triage → extract → verify → score → alert using only the visible data. Log each alert with its simulated time and the prompt/model version.
4. **Score the replay:**
   - recall of the held-out events
   - lead time against the first GDELT article and against BIT's write-up
   - alert precision (share kept)
   - event-study abnormal return (SOXX/QQQ benchmarks, permutation test)
5. **Contamination controls** (§4):
   - Headline numbers use only events after the training cutoff.
   - A recall probe demotes any event the model already knows to calibration.
   - The anonymisation ablation tests whether scores depend on recognising names.
6. **Baselines in the same replay:**
   - recency only
   - engagement only
   - keyword alert ("Anthropic" plus a ticker name)
   
   If we don't beat them, say so and ship the simpler rule.
7. **Not provable by backtest:** P&L. There are too few events, and BIT makes the decisions, not us. The claim is that the system surfaces the right things early, with evidence, at low cost.

### 8.3 How to prove the whole solution works (evidence ladder)
| # | Question a reviewer asks | Evidence | Strength |
|---|---|---|---|
| 1 | Do the parts work? | quote-verification ≥ 98%, field precision, entity F1, kappa me ↔ jury | strong |
| 2 | Does it rank what matters first? | NDCG@10 / P@10 per audience vs baselines on the gold set | moderate |
| 3 | Does it catch what we must not miss? | Recall and lead time on post-cutoff held-out events in the as-of replay, including BIT's own 6 Nov events. Headline: "flagged n days before mainstream coverage and before BIT's write-up" | headline |
| 4 | Do client and system agree? | Score vs the BIT-mentioned label set (precision@k, AUC) | strong, client-specific |
| 5 | Is the signal real? | Event study on PM alerts; adoption check on AI-team "adopt" items | directional; say so |
| 6 | Does it work live, with no hindsight at all? | **Forward test:** run continuously for the final 2–4 weeks before release. Freeze each day's alerts by committing them to git with a timestamp, and grade them later in the thesis-review table at +5 and +20 trading days | strongest; contamination-free |
| 7 | Is it usable and affordable? | Alerts/week, % kept, seconds to verify with vs without citation, $ per kept alert | self-measured, n = 1 |

**Deliverable:** a one-page scorecard in the design doc. Each row gives the number, the sample size, the confidence interval (bootstrap) and the caveat. The things we explicitly do not claim (IC, Sharpe, P&L, time saved) are listed with the reason.

The two hardest results to fake, and so the most persuasive:
1. frozen live alerts graded after the fact
2. beating BIT's own write-up on events BIT actually cared about

## References
- Harvey, Liu & Zhu, "…and the Cross-Section of Expected Returns", RFS 2016 — https://www.nber.org/papers/w20592 [V]
- Bailey & López de Prado, Deflated Sharpe Ratio, JPM 2014 — https://papers.ssrn.com/abstract=2460551 [V]
- Bailey, Borwein, López de Prado & Zhu, Probability of Backtest Overfitting — https://papers.ssrn.com/abstract=2326253 [V]
- MacKinlay, "Event Studies in Economics and Finance", JEL 1997; test-statistic overview — https://www.eventstudytools.com/significance-tests [S]
- Womack, "Do Brokerage Analysts' Recommendations Have Investment Value?", JF 1996 — https://ideas.repec.org/a/bla/jfinan/v51y1996i1p137-67.html [V]
- Alphalens (reloaded) — https://github.com/stefan-jansen/alphalens-reloaded [S]
- BlackRock, alpha innovation via alternative data — https://www.blackrock.com/us/individual/insights/alpha-innovation-via-alt-data [S]
- Lopez-Lira, Tang & Zhu, "The Memorization Problem" — https://arxiv.org/abs/2504.14765 [V]
- Glasserman & Lin, "Assessing Look-Ahead Bias in Stock Return Predictions Generated by GPT Sentiment Analysis" — https://arxiv.org/abs/2309.17322 [V]
- Lopez-Lira & Tang, "Can ChatGPT Forecast Stock Price Movements?" — https://arxiv.org/abs/2304.07619 [V]
- Look-Ahead-Bench — https://arxiv.org/abs/2601.13770 [S]
- DatedGPT — https://arxiv.org/abs/2603.11838 [S]
- FinanceBench — https://patronus.ai/financebench.pdf [S]; FinanceQA — https://arxiv.org/abs/2501.18062 [S]; PortBench — https://arxiv.org/abs/2605.27887 [S]
- S2AND — https://arxiv.org/abs/2103.07534 [V]
- Balyasny AI research platform (press) — https://cfotech.co.uk/story/balyasny-builds-ai-research-platform-for-hedge-fund-teams [S]
- BIT Capital investment approach — https://bitcap.com/en/investmentansatz [V]
- BIT Capital Aktuelle Information, Nov 2026 (Oldenkott) — https://bitcap.com/aktuelle-information-bit-global-technology-leaders-november-2026 [V]
- Beckers Bets transcripts (German pages carry full text): pre-research process — https://bitcap.com/news/elon-musk-hat-sich-mit-seinen-unternehmen-verzettelt-jan-beckers-im-beckers-bets-podcast ; Duolingo — https://bitcap.com/news/fondsmanager-jan-beckers-unsere-daten-bei-duolingo-haben-gezeigt-dass-wir-verkaufen-sollten-podcast ; 15 risk agents and AI bill — https://bitcap.com/news/fondsmanager-beckers-ki-agenten-loesen-den-naechsten-infrastruktur-boom-aus [V]
- BIT Capital management changes (Bielsa CAIO), Dec 2025 — https://bitcap.com/en/news/10587-2-4d5b2 [V]
- Eval tooling comparison (secondary) — https://www.braintrust.dev/articles/braintrust-vs-promptfoo [S, vendor]
