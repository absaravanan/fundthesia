# Trading-R1 (TauricResearch/Trading-R1 + arXiv 2509.11420)

Deep dive, 2026-11-13. Clone: shallow, HEAD `b50c941`, read-only.

## 1. Facts

- **Repo:** github.com/TauricResearch/Trading-R1. 674 stars, 83 forks, created 2025-09-15. Last commit 2026-11-08 (release 0.1.1). Apache-2.0 (LICENSE and `pyproject.toml`), Python 3.12 plus a Bun/TS TUI.
- **Paper:** arXiv **2509.11420** (verified), "Trading-R1: Financial Trading with LLM Reasoning via Reinforcement Learning", Xiao, Sun, Chen, Wu, Luo, Wang. Only v1 exists, dated 2025-09-14. The abstract promises that a "Trading-R1 Terminal will be released".
- **What is released:** a terminal agent only.
  - The repo was a README stub from 2025-09 until 2026-11-04 (9 commits in total).
  - It is now `trading-r1`, a generic finance research agent: 68 tools, 17 `SKILL.md` workflows, PDF/Telegram/email reports and cron jobs. Market data and the `tauric` model come through the paid `api.tauric.ai/v1` (`trading_r1/providers/builtins.py:28`, `tools/data/tauric.py`). The default model order is OpenAI, Anthropic, Gemini, Tauric, vLLM.
  - **Not released:** no training code, no SFT/GRPO code, no reward functions, no label script and no backtester. A grep for `grpo|reward|TR1-DB` finds nothing.
  - **No weights or dataset:** the HF API returns `[]` for both models and datasets under TauricResearch. Tauric-TR1-DB exists only in the paper.
- **Dependencies:** openai, anthropic, google-genai, pydantic, fastapi, httpx, ddgs, trafilatura, pdfplumber, numpy/scipy, reportlab, cronsim.

## 2. Architecture of the released code (brief)

- **Agent loop:** `runtime/loop.py`, `dispatch.py`, `model_call.py`, `context_budget.py`, `auto_compact.py`.
- **Tools:** `tools/{data,compute,web,core}`.
- **Skills:** `skills/*/SKILL.md`, each with YAML frontmatter that declares `requires_tools`.
- **Service:** `service/` (FastAPI), `scheduler/store.py` (jobs), `delivery/telegram.py`, `report/{pdf,html}.py`.

Two pieces matter to us:

- **`runtime/evidence.py`, an immutable evidence store.** Every data, compute or web tool call becomes an `EvidenceRecord(id="e7", tool, args, payload, output, inputs, provenance, run, recorded_at)`. The dispatcher assigns the IDs; the model never does. Later calls can reference values as `prev:e7.ttm.total_debt`, and `lineage()` walks the `inputs` links back to the sources. When context compaction cuts a tool message, the message is replaced by a `pointer()` string, and the `evidence` tool restores it. In the module's own words, "Compaction never decides what is kept".
- **`contract/spec.py` `Provenance`:** `{source, subject, view, as_of, method}` on every tool result.
- **Grounding prompt (`runtime/prompts.py` `_GROUNDING`/`_OUTPUT`):**
  - Numbered `[N]` citations apply only to sources the agent actually `visit`ed. A search snippet counts as "not yet grounded".
  - Figures that come from tools carry no marker, because the tool call is their provenance.
  - The prompt keeps reported facts apart from projections ("analysts expect …").
  - "A cause comes before the move it explains."

## 3. Paper: data pipeline (Tauric-TR1-DB)

- **Sources:**
  - News: Finnhub and a Google News scraper.
  - Prices: Yahoo OHLCV, with stockstats indicators.
  - Fundamentals: SimFin and SEC 10-K/10-Q filings.
  - Sentiment: Finnhub insider sentiment and transactions, plus Yahoo analyst recommendations.
  - Macro: FRED.
- **Sample per (ticker, day):**
  - News is bucketed by recency: t−3..t (max 10 items), t−4..t−10 (max 20), t−11..t−30 (max 20).
  - 15-day OHLCV, indicators computed over a 2-year lookback, insider data at 90 days and 2 years, FRED first-of-month values.
  - **20 randomized input subsets per pair**, so the model learns to reason with missing modalities. Inputs run to 20–30k tokens.
- **Look-ahead controls:** stated as "strict pre/post ordering". SimFin data is kept only if published on or before t. **Weak spot:** SEC 10-Q/10-K filings are mapped to *all dates in their reporting window*, which can expose a quarter's filing to dates before it was filed.
- **Size:** 14 tickers (NVDA, MSFT, AAPL, META, AMZN, TSLA, BRK, JPM, LLY, JNJ, XOM, CVX, SPY, QQQ), 2024-01-01 to 2025-05-31, about 354 trading days, about 100k samples.
- **Base model:** Qwen3-4B, with LoRA SFT on 8×H100 and RL on 8×H200. The paper states no knowledge cutoff for the model.

## 4. Thesis format

- **Output structure:** `<think>…</think>`, then category-tagged sections (`<fundamentals>`, `<technical>`, `<news>`, `<valuation>`, `<risk_assessment>`, `<macro>`, `<balance_sheet>`, `<analyst_coverage>`, `<conclusion>`), then a decision written as `[[[BUY]]]`.
- **Length:** theses are 6–8k tokens.
- **Claim unit:** the "opinion + quote + source" bullet. The opinion is the text before the first citation, the *quote is in italics*, and the `source` is in backticks.
  - Example claim: "Revenue increased to $14.9B in Q1 2025 with Gross Profit of $10.1B…"
- **Evidence reward (Stage II):**
  - `R_bullet = 0.4·R_opinion + 0.35·[quote] + 0.25·[source]`.
  - R_opinion is 1 for 15–90 words with a citation, and is capped at 0.3 if there is no citation.
  - The ideal is 4–7 bullets per section. Scores are aggregated harmonically.
  - **The check is markup-only.** Nothing in the paper says quotes are matched against the input text, so a fabricated italic quote scores full marks.
- **Structure reward:** `0.6·R_count (5–7 sections) + 0.4·mean(0.3 headers + 0.4 bullets + 0.2 bold + 0.1 tables)`. The conclusion section is mandatory.

## 5. Labels, reward and curriculum

**Labels (Algorithm 1):**

- `EMA = P.ewm(span=3)`. For τ ∈ {3, 7, 15}: `R_τ = (EMA − EMA.shift(τ))/EMA.shift(τ)`, `S_τ = R_τ / rolling20.std(R_τ)`.
- The composite signal is `0.3·S₃ + 0.5·S₇ + 0.2·S₁₅`. The paper calls these weights "empirically-determined".
- Per-asset quantile cuts at q = {0.03, 0.15, 0.53, 0.85} give five classes: Strong Sell 3%, Sell 12%, Hold 38%, Buy 32%, Strong Buy 15%. The bull skew is deliberate.
- **Bug or ambiguity:** the text says "forward returns", but `shift(+τ)` as printed is *trailing*. If the code matches the printout, the labels describe past momentum.
- Quantiles are computed over the whole sample, which uses future distribution information.

**Decision reward:** an asymmetric 5×5 matrix with prediction on the rows and truth on the columns.

- The diagonal scores +1 and adjacent same-direction classes score +0.75.
- Strong Buy when the truth is Strong Sell scores −2.0. Strong Sell when the truth is Strong Buy scores −2.25.
- Hold when the truth is Strong Sell scores −1.5 and Hold when the truth is Strong Buy scores −1.5.
- A missing decision scores −1.5.

**RL setup:**

- GRPO with group-normalized advantage, clipping and KL to the SFT reference model. The paper gives no G, ε, β or learning-rate values.
- **Curriculum:** three stages (Structure, then Claims, then Decision). Each stage runs SFT, then RFT, then rejection-sampled self-distillation.

**Reverse reasoning distillation:**

1. o3-mini or o4-mini sees the inputs, and only its final recommendation is kept.
2. A planner LLM infers the reasoning steps that would lead to that recommendation.
3. GPT-4.1-nano expands each step by data modality.
4. Code stitches the pieces into an SFT trace.

**Assessment:** the traces are post-hoc rationalizations of a label.

## 6. Evaluation

- **Setup:** backtest from **2024-06-01 to 2024-08-31** on NVDA, AAPL, MSFT, AMZN, META and SPY, long-short. The text also mentions GOOGL, which is missing from the tables. Metrics are CR, Sharpe, hit rate and MDD.
- **Baselines:**
  - Small models: Qwen3-4B, GPT-4.1-nano/mini.
  - LLMs: GPT-4.1, Llama-3.3, Llama-Scout, Qwen3-32B.
  - Reasoning models: DeepSeek, o3-mini, o4-mini.
  - Ablations: SFT-only and RL-only.
  - **TradingAgents (the same lab's agent) is not a baseline.**
- **Results:**
  - NVDA: 8.08% CR, Sharpe 2.72, HR 70%, MDD 3.8%. The body text says Sharpe 1.88, which contradicts the table.
  - SPY: 3.34% CR, Sharpe 1.60.
  - Baselines beat Trading-R1 on several cells. Qwen3-32B is better on the MSFT, AMZN and SPY Sharpe ratios. GPT-4.1 is better on META's CR, Sharpe and HR.
- **Statistical weaknesses:**
  1. The "held-out" window sits inside the stated Jan-2024 to May-2025 training span.
  2. The window predates the Qwen3 release (Apr 2025), so the outcomes are almost certainly in the pretraining data. The same applies to the o3/o4 teachers.
  3. There is one window of about 63 trading days and six names, with no seeds, CIs, significance tests or transaction costs.
  4. The label-direction ambiguity above.
  5. Text and table numbers are inconsistent.

**Verdict:** a useful *design* reference. The empirical claim is not credible as evidence of alpha.

## 7. Reuse for our system (no fine-tuning, €100, no trading)

| # | Component | Maps to | Adopt mode | Effort |
|---|---|---|---|---|
| 1 | **Vol-adjusted multi-horizon outcome label.** `S_h = AR_h / σ20` (abnormal return vs §8.7 benchmark, divided by trailing 20-day vol), at h ∈ {5d, 20d}. Use it to resolve `forecast.direction` and as a graded 5-bucket outcome in the §8.10 thesis-review table. Fix the label to be strictly forward (`shift(-h)`), with σ computed only from data ≤ t, and fixed thresholds (e.g. ±0.5σ, ±1.5σ) rather than full-sample quantiles. | eval §8.10/§8.10c (D8/G8) | reimplement idea | S |
| 2 | **Asymmetric cost matrix.** Penalize confident wrong-direction calls more than a missed move. Report it next to Brier as a "PM-cost" score; Brier alone treats misses symmetrically. | §8.10c report | reimplement (we choose the values) | S |
| 3 | **Opinion + verbatim quote + source claim unit.** This matches our `Insight` evidence span. Add what they lack: deterministic quote-in-source matching (our verify stage already does this). | extract → verify, PM alert body | reimplement | S |
| 4 | **Sectioned alert/digest scaffold** (claim, evidence, risk, conclusion + decision token) and its structure-reward heuristics, reused as a cheap **deterministic lint** on digests (section count, mandatory conclusion, citation density per bullet) rather than as RL reward. | digests, eval rubric | reimplement | S |
| 5 | **Evidence store with harness-assigned IDs and lineage** (`runtime/evidence.py`). Immutable records, `prev:eN.path` value passing, pointer-on-compaction. Good pattern for the deep-dive and chat agents, so numbers trace back to tool calls. | deep-dive agent, analyst chat, MCP out | copy/adapt (Apache-2.0, keep NOTICE) | M |
| 6 | **`Provenance{source, subject, as_of, method}`** on every tool result, plus the grounding prompt rules (snippet ≠ evidence; reported vs projected; cause before move). | connectors → Insight schema; agent system prompts | copy prompt ideas | S |
| 7 | **As-of discipline from the paper's gaps:** use the publication timestamp per item (never a period window, unlike their SEC mapping), recency-bucketed context windows, and a replay window strictly after the model's training cutoff. | ingest, as-of replay eval | reimplement | S |
| 8 | **Random modality dropout** (20 input subsets per sample) as a *robustness probe*: re-run extraction with a source removed and check the claim survives or is downgraded. | eval (optional) | idea only | M |

**Do not adopt:** reverse reasoning distillation (rationalization), any fine-tuning, the backtest design, or the paid Tauric data API.

**Licence:** the released code is Apache-2.0, so it can be copied into an MIT/Apache repo with attribution and NOTICE. Paper formulas are ideas and can be reimplemented freely.
