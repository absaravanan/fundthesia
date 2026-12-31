# daily_stock_analysis (ZhuLinsen/daily_stock_analysis): code-level deep dive

## 1. Facts
- **Stars:** about 71k. **Last commit:** 2026-11-13 (`ab69720`).
- **Licence:** **MIT** (LICENSE, © 2026 ZhuLinsen). We can copy code if we keep the notice.
- **Language:** Python, about 190k LOC, plus a web UI (`apps/`), a desktop build and bots.
- **Dependencies:**
  - **LLM client:** litellm, used for every model.
  - **Search:** tavily-python and google-search-results (SerpAPI). Bocha, Brave, SearXNG, Anspire and MiniMax are called directly over HTTP.
  - **Data and storage:** SQLAlchemy, pandas, exchange-calendars, tenacity, json-repair, tiktoken.
  - **Market data:** efinance, akshare, tushare, baostock, yfinance and longbridge, in a fallback chain.

## 2. Architecture map
```
main.py ── trading-day filter (_compute_trading_day_filter, exchange-calendars) ── schedule / GH Actions
  └─ src/core/pipeline.py  StockAnalysisPipeline.run → process_single_stock → analyze_stock
       Step1 realtime quote (data_provider/base.py DataFetcherManager, failover + circuit breaker)
       Step2 chip distribution · 2.5 fundamentals · 3 trend analysis (rule-based, src/stock_analyzer)
       Step4 search_service.search_comprehensive_intel (news / risk / earnings)  · 4.5 social sentiment
       Step5-6 context build (+ daily_market_context) · Step7 LLM (src/analyzer.py) OR agent (src/agent/orchestrator.py)
       Step7.x deterministic fallbacks/guardrails · Step8 save history (src/storage.py, SQLAlchemy)
     → _send_notifications (14 senders in src/notification_sender/) → record_notification_run
  api/ (FastAPI v1: analysis, history, backtest, portfolio, agent chat) · apps/ web UI · bot/ (DingTalk/Feishu/Telegram)
  src/services/backtest_service.py + src/core/backtest_engine.py · src/agent/memory.py (calibration)
  strategies/*.yaml (15 "skills") · evals/agent_trajectory (golden_samples.json, metrics.py)
```

## 3. Reusable components

### 3.1 Scheduling (`.github/workflows/00-daily-analysis.yml`, `docker/`, `main.py`)
- **Triggers:** a cron of `0 10 * * 1-5`, plus `workflow_dispatch` with a `mode` input (full, market-only or stocks-only) and `force_run`.
- **Concurrency:** `concurrency: {group: stock-analysis, cancel-in-progress: false}`.
- **Start jitter:** the job sleeps `$RANDOM % 60` seconds before starting.
- **Trading-day gate:** `_compute_trading_day_filter` drops tickers whose market is closed and skips the run entirely when nothing is left.
- **Our stage:** scheduler. We already have Procrastinate. Two ideas are worth copying:
  - a market-calendar gate for jobs that only matter to portfolio managers (EDGAR or price-reaction features), which saves spend on weekends;
  - a "never overlap runs" lock.
- **Effort: S.**

### 3.2 Search-provider fallback (`src/search_service.py`)
- **`BaseSearchProvider` (l.290):**
  - Cycles round-robin through *several API keys per provider*.
  - Gives each key an error counter. A key with 3 or more errors is skipped, each success decrements the counter, and if every key is bad all counters reset.
  - Uses one `_execute_search` method that times the call and records success or error.
- **`SearchService.search_stock_news` (l.4021):**
  - Tries the providers in priority order (Bocha → Tavily → Brave → SerpAPI → Anspire → MiniMax → SearXNG) and **moves on to the next provider when a response is empty after filtering**, not only on errors.
  - Keeps a cache with a single-flight wait (`search_stock_news_cache_wait`).
  - Writes per-provider telemetry through `record_provider_run_started` and `_record_news_search_run`.
- **`_filter_news_response` (l.3687):** a hard recency filter.
  - It parses `published_date` and drops items that are older than `search_days`, dated in the future beyond a tolerance, or undated (unless `keep_unknown` is set).
  - The "undated is dropped" rule is useful for us.
- **Our stage:** ingest (web-search connector) and the deep-dive agent's search tool. **Adoption:** copy and adapt the key-pool and fallback skeleton (MIT). **Effort: S–M.**

### 3.3 Decision-dashboard schema (`src/schemas/report_schema.py`, prompt in `src/analyzer.py` `_DASHBOARD_JSON_HEAD_EN` l.2343)
- **Top-level fields:** `sentiment_score 0-100`, `trend_prediction`, `operation_advice`, `decision_type`, `action` (an enum), `guardrail_reason` and `confidence_level`.
- **`dashboard` sub-objects:**
  - `core_conclusion{one_sentence ≤30 words, signal_type, time_sensitivity (Act now / Today / This week / No rush), position_advice{no_position, has_position}}`
  - `data_perspective{…}`
  - `intelligence{latest_news, risk_alerts[], positive_catalysts[], earnings_outlook, sentiment_summary}`
  - `battle_plan{sniper_points, position_strategy, action_checklist[]}`
  - `phase_decision{watch_conditions[], next_check_time, confidence_reason, data_limitations[]}`
  - `signal_attribution{technical_indicators, news_sentiment, fundamentals, market_conditions (0-100 each), strongest_bullish_signal, strongest_bearish_signal}`
- **Our stage:** the Insight / PM-digest card. Fields worth adopting:
  - `one_sentence`, which maps to our headline;
  - `time_sensitivity`, which maps to urgency;
  - `position_advice` split by audience, which maps to our PM vs AI-team split ("if you hold NVDA… / if you are evaluating the model…");
  - `risk_alerts` vs `positive_catalysts`, which maps to the thesis impact sign;
  - `data_limitations[]` and `confidence_reason`, which give us honesty about the evidence;
  - `watch_conditions` and `next_check_time`, which give us follow-up triggers.
- **Effort: S.**

### 3.4 Deterministic post-LLM guardrails (`src/analyzer.py` l.375–520, 1410–1480)
- **Missing-field backfill:** the analyzer lists missing required fields (`sentiment_score`, `operation_advice`, `dashboard.core_conclusion.one_sentence`, `sniper_points.stop_loss`) and fills them from fallbacks.
- **Score clamping:** `_bound_hold_watch_sentiment_score` clamps the score to the range 45–59 when the final action is hold or watch, so the score and the action cannot contradict each other.
- **Calibration audit:** `_record_decision_score_calibration` stores `raw_score`, `adjusted_score`, `final_action` and `guardrail_reason` in `dashboard.decision_score_calibration`.
- **Rule-based fallbacks:** `pipeline._apply_trend_fallback` fills fields from the rule-based trend result when the LLM output is incomplete.
- **Our stage:** verify and score. This is exactly our "code decides, LLM proposes" rule: keep the raw LLM output and the adjusted value side by side, with a reason. **Effort: S.**

### 3.5 Multi-agent "ask a stock" (`src/agent/orchestrator.py`, `agents/*`, `risk_override.py`, `disagreement.py`, `strategies/*.yaml`)
- **Modes (l.9–12):**
  - `quick`: Technical → Decision.
  - `standard`: Technical → Intel → Decision.
  - `full`: adds Risk.
  - `specialist`: adds a batch of skill agents.
- **Timeouts:** each agent has its own timeout, and the whole pipeline has a 600-second budget (`agent_orchestrator_timeout_s`).
- **Risk override (`risk_override.py`):**
  - The enum outcomes are `RISK_VETO` and `RISK_DOWNGRADE` (one or two steps).
  - `_VALID_DOWNGRADE_TRANSITIONS` allows only buy→hold, buy→sell and hold→sell.
  - Every outcome is classified with an exhaustive `RiskApplicationReason`.
- **Disagreement (`disagreement.py`):** builds a conflict summary across the agents' opinions and classifies the conflict type.
- **Strategies:** each strategy is a YAML file with `name`, `required_tools`, `market_regimes`, `default_priority`, `aliases` and an `instructions` block. Strategies are selected by regime or alias, for example the five-step framework in `event_driven.yaml`.
- **Our stage:** deep-dive agent and analyst chat. Worth reusing:
  - modes chosen by cost;
  - the risk agent's veto, as a typed one-way transition table;
  - a disagreement summary surfaced to the user;
  - "skills as YAML", for example a lab-launch skill or a hiring-signal skill.
- **Effort: M.**

### 3.6 Backtest and outcome calibration (`src/core/backtest_engine.py`, `src/services/backtest_service.py`, `src/agent/memory.py`)
- **Outcome classification (`BacktestEngine._classify_outcome`):**
  - The return over `eval_window_days` (default 10) is compared with `neutral_band_pct=2.0`.
  - For an expected move of "up": a return of +band or more is a win, −band or less is a loss, and anything between is neutral.
  - The engine also handles `down`, `not_down` and `flat`.
- **Summary metrics (`compute_summary`):**
  - `direction_accuracy_pct` excludes neutral outcomes.
  - `win_rate_pct` is wins / (wins + losses).
  - It also reports the neutral rate and the average return.
- **Insufficient data:** an item with too few forward bars is marked `insufficient_data` rather than counted.
- **Confidence calibration (`AgentMemory.get_calibration`):**
  - The factor is `clamp(historical_accuracy / avg_confidence, 0.5, 1.5)`.
  - It applies only when there are at least 30 samples (`_MIN_CALIBRATION_SAMPLES`).
  - Skill weights are auto-adjusted from attributable outcomes (`agent_skill_autoweight`, `SkillAggregator`).
- **Our stage:** score evaluation, as an as-of eval of alerts against the ticker's abnormal return over N days.
  - The neutral band and the "insufficient data" state transfer directly.
  - The min-sample calibration gate is a good guard for our logistic model.
- **Effort: M.**

### 3.7 Notification fan-out (`pipeline._send_notifications` l.3806)
- **Channels:** 14 senders (`src/notification_sender/`), among them WeChat, Feishu, Telegram, email, Slack, Discord, ntfy, Gotify, Pushover and a custom webhook.
- **Isolation:** `_send_channel_safely` wraps each channel, so one failing channel does not stop the others.
- **Ledger:** `record_notification_run` writes one row per channel with status, error and a run snapshot. That is a delivery ledger.
- **Fallback:** if delivery fails, the report is saved to a local file.
- **Our stage:** alerting. **Effort: S.**

### 3.8 Budget guardrails
These are weaker than the name suggests.
- **Research agent:** `research.py` stops when `tokens_used ≥ token_budget` (30k) or when its wall-clock timeout is hit.
- **Chat compression:** `AgentContextCompressionPreset` sets the chat-compression thresholds, for example 12k tokens triggers compression and the summary targets 1.5k.
- **Usage telemetry:** `src/llm/usage.py` normalises litellm usage across providers. It also attaches HMACs over the prompt messages, which is an audit of prompt stability.
- **Gap:** there is **no global spend cap**, only per-task token budgets.
- **Our stage:** the €100 budget. Copy the per-task token budget and the usage normaliser, but add a hard global ledger. changedetection.io has a better pattern for this (monthly budget plus `budget_action`).
- **Effort: S.**

## 4. Prompt and schema patterns
- **One JSON schema in every prompt language:** the English and Chinese prompts mirror each other section by section, with identical keys and enums, so small models are not biased toward one output language (#2352).
- **`guardrail_reason`:** the model must explain itself whenever the score band and the action disagree.
- **Audience-split advice (`no_position` / `has_position`):** this maps to our PM vs AI-team split.
- **`data_limitations[]` in the output:** the model declares which evidence was missing or stale.
- **Strategy YAML:** the `instructions` block forces the model to classify an event type, then the impact path, then whether the market has already priced it in, then a plan. It also says that stale or undated information "cannot be primary evidence".

## 5. Pitfalls and anti-patterns
- **Oversized modules:** `pipeline.py` is 4.4k LOC, `analyzer.py` 5.8k, `search_service.py` 5k and `config.py` 3.9k. There is heavy fallback-on-fallback code and many `except Exception: pass`-style degradations, which hide real failures.
- **Keyword-based backtest:** `infer_direction_expected` maps free-text advice to a direction with keyword matching and a negation check. Use a structured `action` enum instead.
- **Pydantic schema is too loose:** every field is `Optional[Union[int, float, str]]`, so it does not enforce anything. Our `Insight` must be strict.
- **Arbitrary score clamping:** clamping to 45–59 hides model miscalibration rather than measuring it.
- **No global cost ceiling.**
- **Scraping fragility:** the scraped Chinese market-data sources need a six-deep fallback chain.

## 6. Licence
MIT means we may **copy with attribution**. Good candidates are the search-provider key pool and fallback, `_filter_news_response`, the backtest outcome classifier and `compute_summary`, the calibration factor, and the dashboard schema as a starting point.
