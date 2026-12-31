# ai-hedge-fund (virattt) — code-level deep dive

## 1. Facts
- **Stars:** ~64.7k. **Last commit:** 2026-11-09 (`5c553b5`). **Licence:** MIT (LICENSE checked, © 2024 Virat Singh). **Language:** Python 3.11.
- **Deps (poetry):** langchain-anthropic/openai/deepseek/google-genai/xai, pandas, numpy, scipy, pydantic 2, pyyaml, textual (TUI), rich, and optionally x402 (pay-per-call Financial Datasets).
- **Note:** the repo has been rewritten into a `hedge_fund/` package (~13.6k LOC excluding tests). There is no LangGraph any more: it is a plain deterministic pipeline in which LLM personas are just one kind of `AlphaModel`.

## 2. Architecture map
```
fund/spec.py:FundSpec (YAML mandate: strategies[models+weights], RiskLimits, costs, AllocationPolicy)
  └ strategies/*.yaml (deep-value, earnings-drift, fundamental-ls, inflections)
pipeline/clock.py   DailyClock / LiveClock / BarClock: which session may be looked at, assessment cutoff
pipeline/stages.py  assess → construct → risk → validate → DecisionRecord
  signals/base.py:AlphaModel.predict(ticker, date, data) -> Signal[-1..1]
     ├ QuantModel (pead.py)
     └ LLMAgent (llm_agent.py) ← buffett/munger/graham/lynch/druckenmiller (persona = system prompt)
        features/snapshot.py:FundamentalsSnapshot (point-in-time; render(blind))
        llm/client.py (make_llm, extract_json) · llm/cache.py:PromptCache · llm/contract.py (Jev typed Qs)
  portfolio/construction.py:blend_signals → target weights
  risk/limits.py:apply_limits → clamped weights + ClampEvent audit
  portfolio/validation.py:validate_targets
scorecard/analysts.py (hit rate, slugging, rank IC per analyst) · strategies.py · allocation.py (reweight)
paper/ledger.py (hash-chained SessionRecords, kill switch) · paper/runner.py · backtesting/fund.py
data/client.py (Financial Datasets) · data/cached.py (disk cache, fail-loud)
tui/* (Textual UI)
```

## 3. Components worth reusing

### 3.1 Signal interface with abstain-on-failure
- **Paths:** `signals/base.py:AlphaModel`, `signals/llm_agent.py:LLMAgent.predict`.
- **How:** every model returns `Signal(model_name, ticker, date, value∈[-1,1], reasoning, metadata)` and declares the class vars `investment_approach` and `horizon_days`. The failure contract is written in the module docstring:
  - A **data-layer error propagates** (fail loud), because a broken snapshot must never silently become a neutral view.
  - `InsufficientData`, an LLM call failure or a parse failure each **abstain**: `value=0.0, metadata.abstained=True, abstain_reason`.
  - Abstentions are excluded from blend averages and counted separately in the scorecard. A neutral view still votes.
  - The value is computed as `sign(signal) * confidence/100`.
- **Maps to:** triage and extract. Our `Insight` extractor should return an explicit `abstained` with a reason, rather than an empty or neutral insight, and the scorer must exclude abstentions. **Adopt:** copy the contract. **Effort: S.**

### 3.2 Prompt cache keyed on (agent, model, prompt) = audit record
- **Path:** `llm/cache.py`.
```python
def prompt_key(agent, model, system, user) -> str:
    payload = f"{agent}|{model}|{system}|{user}"
    return hashlib.sha256(payload.encode()).hexdigest()[:24]
```
- **How:** one JSON file per decision holds `{agent, model, ticker, as_of, snapshot_hash, system, user, response, parsed | parse_error | call_error, created_at}`. The cache serves three purposes at once: a cost cache (a rerun is $0), the exact prompt and response behind every signal for replay, and a debug trail (unparseable raw responses are kept). Only entries containing `"parsed"` count as hits, so failures are retried.
- **The trick that makes it pay:** `FundamentalsSnapshot.render()` is deliberately **date-free**, and `content_hash` excludes `as_of`. Two dates between filings therefore produce an identical prompt, and the second costs nothing. Intraday context is bucketed so that quiet bars also hit the cache.
- **Maps to:** triage and extract cost control under the €100 budget, and the eval harness (replaying extract over an as-of window).
- **Adopt:** reimplement as a Postgres `llm_call` table keyed on sha256(stage|model|prompt_version|system|user). Mirror it into MLflow traces. **Effort: S.**

### 3.3 "Blind" prompt mode (training-memory leak control)
- **Path:** `features/snapshot.py:FundamentalsSnapshot._render_blind`, `features/intraday.py:render(blind)`.
- **How:**
  - Withheld: the ticker becomes "Company: (withheld)", industry is dropped (sector stays), and calendar dates become period labels `t-0, t-1…`.
  - Absolute dollar values go: per-share series (EPS, BVPS, FCF/sh) are **indexed to the oldest period = 100**, and market cap is replaced by a **size percentile in 5-point steps** from a market-equity breakpoints table (`features/breakpoints.py`).
  - Intraday blind mode keeps the earnings surprise band but drops headlines and the clock.
  - The docstring is candid that this "reduces recall rather than removing it (distinctive ratio profiles can still give a large company away)".
  - Backtests set `blind=True`. Live runs render unblinded.
- **Maps to:** the score eval and verify stages. We cannot fully blind lab news, but for **as-of eval of the scorer/judge** we can mask lab and person names and dates (e.g. "Lab A", "t-0") to measure how much our LLM triage leans on memorised outcomes. **Adopt:** idea only. **Effort: M.**

### 3.4 Deterministic portfolio construction
- **Path:** `portfolio/construction.py:blend_signals`.
- **How:**
  - It takes a weighted mean of non-abstaining signals per ticker (`conviction`).
  - It also computes a separate "short assessment" in which long-only analysts contribute only `max(value, 0)`. A long-only bear can therefore cut ownership but never create a short.
  - Score = `max(conviction, 0) + min(short_assessment, 0)` (the second term is zero when long-only). Scores are normalised to `gross_target`. Dollar-neutral splits gross half and half, or goes flat with a `flat_reason` when a side is missing.
  - Every input is validated (finite values, in [-1,1], positive weights), and invalid input raises.
- **Maps to:** route/alert, with "code scores". The permission-aware blend (which source may push which direction) maps onto "which sources may raise severity vs only lower it". **Effort: S.**

### 3.5 Risk limits: only shrink, audit every clamp
- **Path:** `risk/limits.py:RiskLimits, apply_limits, ClampEvent`.
- **How:** "Conviction requests, risk disposes."
  - Seven stages, each of which **only shrinks**: per-name cap, net cap (scale the heavier side), then whole-book scalers in a fixed order (sector, beta, volatility, drawdown halving, gross).
  - Removed exposure is **not redistributed** (it stays in cash). Redistributing would let the risk stage increase positions.
  - Every firing emits a `ClampEvent(limit, ticker|None, sector, before, after)`. `RiskLimits` is pydantic with `extra="forbid"`, and a validator enforces halve < stop.
  - Serializers drop unset fields so old hashed ledger records keep hashing identically.
- **Maps to:** route/alert caps. Rate limits per lab, ticker or channel should be implemented as only-shrink clamps that emit an audit event, e.g. "alert suppressed: max_alerts_per_ticker_per_day, before 5, after 3". **Effort: S.**

### 3.6 Scorecard → reweighting
- **Paths:** `scorecard/analysts.py:score_analysts`, `scorecard/allocation.py:allocate`, `fund/spec.py:AllocationPolicy.multiplier`.
- **How:**
  - Each view is graded at the **model's own `horizon_days`**. A view whose horizon has not elapsed is pending: counted, not graded.
  - Metrics: hit rate and slugging on **excess** return vs the benchmark (so a long-only analyst gets no free credit in a bull market), plus per-date **Spearman rank IC**, which needs at least 3 names per date. The scorecard then takes the mean, spread and **t-stat** of the IC series.
  - Reweight: `mult = clamp(1 + slope*t_stat, floor=0.25, cap=2.0)` (slope 0.25), and 1.0 when `n < min_evidence`. This is shrinkage toward the mandate prior. The allocation is derived from the ledger at the point of use and stamped on the DecisionRecord, never stored separately.
- **Maps to:** score. Weight our sources or extract-models by a t-stat of their alert precision, with a floor and cap. **Effort: M.**

### 3.7 Hash-chained ledger
- **Paths:** `paper/ledger.py:Ledger`, `pipeline/session.py:SessionRecord.compute_hash`.
- **How:**
  - One JSON file per session. Each record carries `prev_hash`, its own `hash = sha256(model_dump_json(exclude={"hash"}))` and a `mandate_hash`.
  - `append` refuses a duplicate session, an out-of-order session, a broken chain or a hash mismatch.
  - State is **never stored**. It is rebuilt by folding `next_state` over the chain. Checkpoints are only caches, and `replay(full=True)` re-verifies every link.
  - `control.json` is a kill switch that `advance` checks first. Superseded records are moved aside, not deleted.
- **Maps to:** the alert/digest audit trail. A tamper-evident chain of emitted alerts (with prompt keys) is a cheap way to show PMs what was known when. **Effort: S–M.**

## 4. Prompt and schema patterns worth copying
- Each persona prompt (`signals/buffett.py`) follows the same shape: a numbered checklist, then signal rules per label, then a confidence rubric in bands (90–100 / 70–89 / 40–69 / 10–39). Two hard rules are included: "Treat the most recent filing date shown as the present… do not use knowledge after it" and "If insufficient, say so and go neutral". It ends with JSON-only output `{signal, confidence, reasoning (2-4 sentences)}`.
- `extract_json` parses a ```` ```json ```` fence first, then the whole string, then the first balanced `{…}`. `_parse` validates the enum and range, and raising leads to abstention.
- `llm/contract.py` (Jev): the persona prompt goes in as *reference state*, with typed questions that "override its prose/output instructions". There is a 5-level evidence-strength rubric. The **contract version is part of the cache identity**: bump it when question semantics change. We should copy this for the triage/extract prompt version in our cache key.

## 5. Pitfalls and anti-patterns
- Personas ("You are Warren Buffett") invite memorised outcomes in unblinded mode. The repo's own blind mode admits this.
- File-per-call JSON cache in `~/.hedge-fund` has no eviction or concurrency control, and a 24-hex truncated key.
- `QuantModel._safe_float` defaults NaN to 0.0, which can silently neutralise features.
- The sector cap scales the *whole* book, so innocent sectors shrink too. The code says this on the record.
- The data client is a single vendor (Financial Datasets, paid), with no fallback chain.

## 6. Licence
MIT. Free to copy with the copyright notice. The candidates for verbatim copying are `llm/cache.py`, `risk/limits.py`'s structure, `extract_json` and the ledger chain logic.
