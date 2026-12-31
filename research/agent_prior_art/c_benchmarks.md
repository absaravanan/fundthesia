# C. Finance-agent benchmarks and leakage research (raw notes, 2026-11-12)

The AMA, LiveTradeBench and AI-Trader papers were read in full. Everything else comes from search summaries, so per-model numbers should be checked against the source before quoting.

## Static QA and research quality (knowledge and retrieval, not alpha)

| Benchmark | Measures | Leakage control | Headline result | Reuse for us |
|---|---|---|---|---|
| [FinBen / PIXIU](https://github.com/The-FinAI/PIXIU) | 42 datasets across 24 tasks (IE, QA, generation, risk, forecasting, a small trading task) | None | GPT-4 best on QA; a Sharpe above 1 on trading is suspect | Low: sentiment and news-classification subsets as component tests |
| [FinanceBench (Patronus)](https://github.com/patronus-ai/financebench) | 10-K/10-Q open-book QA (150 questions open) | None | GPT-4-Turbo with RAG failed 81% of questions | Grounding layer only |
| [Vals AI Finance Agent](https://vals.ai/benchmarks) (sample: vals-ai/finance-agent) | Analyst tasks with EDGAR and web tools, graded against an expert rubric | Versions get refreshed (v1 is saturated) | Opus 5.5 leads v2.1 at about 68%, with the top 3 within one point (version labels need checking) | Medium: template for rubric-graded memos |
| [FinSearchComp](https://arxiv.org/abs/2509.13160) (ICLR 2026) | 635 questions in 3 tiers: time-sensitive fetch, simple historical, complex historical | Tier 1 needs live data | Models without search score 0% on T1. Most models score under 30% on T3, against 51–77% for humans | Medium-high: retrieval-layer tests |
| [BizFinBench](https://github.com/HiThink-Research/BizFinBench), FinEval | Chinese-language business and finance QA | None | No model dominates | Low |

## Historical-decision benchmarks

| Benchmark | Setup | Leakage control | Result |
|---|---|---|---|
| [InvestorBench](https://github.com/felis33/INVESTOR-BENCH) (ACL 2025) | FinMem-style agent across 13 LLM backbones; stocks, crypto, ETFs | Pre-cutoff windows, so high risk | Proprietary models beat open ones; scores are not trustworthy |
| [StockBench](https://arxiv.org/abs/2510.02209) | Daily buy/sell/hold on 20 Dow stocks | **Window (Mar–Jul 2025) set after the models' training cutoffs, with rolling refresh** | Buy-and-hold returned +0.4%. Most agents did not beat it on return but had lower drawdown |

## Live / forward arenas (the main leakage defence)

| Arena | Setup | Result |
|---|---|---|
| [DeepFund](https://github.com/HKUSTDial/DeepFund) ([paper](https://arxiv.org/abs/2505.11065), NeurIPS 2025 D&B, "Time Travel is Cheating") | Multi-agent analysts feed a manager, trading on real-time post-cutoff data, with a dashboard | Most of the 9 LLMs lost money live |
| [Agent Market Arena](https://arxiv.org/abs/2510.11695) ([live](https://ama.thefin.ai/live)) | 4 agent frameworks × 5 LLMs trading TSLA, BMRN, BTC and ETH live from Aug to Sep 2025 | On TSLA none beat buy-and-hold (+46.9%; best agent +40.8%). On BMRN most beat buy-and-hold. **Architecture mattered more than the backbone LLM** |
| [LiveTradeBench](https://github.com/ulab-uiuc/live-trade-bench) (PolyForm NC) | 21 LLMs over 50 live days, stocks and Polymarket | **LMArena rank does not predict trading results** |
| [AI-Trader](https://github.com/HKUDS/AI-Trader) ([paper](https://arxiv.org/abs/2512.10971)) | Live NDX100 hourly, SSE-50 and crypto. Agents start with minimal context and must search for information | Poor returns and weak risk control |
| Nof1 Alpha Arena (closed, real money) | 6 LLMs × $10k on crypto perpetual futures | Qwen3-Max +22%; GPT-5 about −62%. n=1 per model, so anecdotal |
| [FutureX](https://arxiv.org/abs/2508.11987) (ICLR 2026) | Questions collected daily and resolved later | Agents were fooled by fake web pages |
| [Prophet Arena](https://arxiv.org/abs/2510.17638) (ICLR 2026) | 1,300+ resolved events; Brier score, calibration, economic value against market prices | LLMs beat prediction markets at long horizons; markets win near resolution |

## Look-ahead and memorisation papers
- [Lopez-Lira, Tang & Zhu, "The Memorization Problem"](https://arxiv.org/abs/2504.14765). Models memorise market data. Prompting them to respect a date does not work, and masking entity names fails because models re-identify the entity. Backtests run before a model's training cutoff are compromised.
- [Gao, Jiang & Yan, "Detecting Lookahead Bias"](https://arxiv.org/abs/2512.23847). The LAP statistical test shows memorisation inflates headline→return and earnings-call results.
- [Li, Wang & Ma, FinCAD](https://arxiv.org/abs/2605.24564). Decoding-time suppression of memorised outcomes cuts in-sample returns by up to 67% on memorised dates, while out-of-sample results are unchanged.

## What is now standard practice
1. Any claim about returns needs forward or live testing, or at least a window after the model's training cutoff.
2. Strict as-of data: decisions are timestamped and frozen before the outcome is known.
3. Metrics: cumulative return, Sharpe, max drawdown and win rate against buy-and-hold. For forecasting, also Brier score and calibration against market-implied odds.
4. The results so far are sobering. Agents rarely beat buy-and-hold, and the wins they do show are mostly lower drawdown.
5. Live windows of 17–60 days with n=1 are statistically weak. Results need multiple runs and significance tests.
6. Web-enabled agents can be fooled by fake pages.
7. Evaluate each layer separately (retrieval, research quality, signal accuracy and calibration, then P&L).

**Most reusable for us:** the Prophet Arena / FutureX pattern of logging each signal as a dated probabilistic claim about an outcome that will resolve, then scoring Brier, calibration and hit rate once it does. Also FinSearchComp tiers for the retrieval layer and Vals-style rubric grading for memos.
