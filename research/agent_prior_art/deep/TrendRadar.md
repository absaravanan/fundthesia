# TrendRadar (sansan0/TrendRadar): code-level deep dive

## 1. Facts
- **Stars:** about 63.6k. **Last commit:** 2026-11-05 (`8a31662`). **Version:** 6.11.0.
- **Licence:** **GPL-3.0** (LICENSE). This is copyleft, so for our public MIT/Apache repo we can take **ideas only, not code**.
- **Language:** Python 3.12, about 35k LOC.
- **Dependencies:** requests, feedparser, PyYAML, litellm, json-repair, tenacity, fastmcp 2.12, boto3 (S3 remote storage).
- **Hot-list source:** the ranked lists come from the third-party NewsNow API (`newsnow.busiyi.world/api/s`). TrendRadar does not scrape them itself.

## 2. Architecture map
```
__main__.py (1.7k LOC orchestrator) ── core/scheduler.py + config/timeline.yaml (period presets)
  ├─ crawler/fetcher.py  DataFetcher → NewsNow API per platform_id (rank-ordered lists), domain-safety check
  ├─ crawler/rss/{fetcher,parser}.py  feedparser, freshness filter per feed (max_age_days)
  ├─ storage/{local,remote,manager}.py + sqlite_mixin.py  per-day SQLite: output/news/YYYY-MM-DD.db, output/rss/YYYY-MM-DD.db
  ├─ core/frequency.py  keyword DSL → matches_word_groups()
  ├─ ai/filter_pipeline.py + ai/filter.py  LLM interest tags + batched classification + min_score
  ├─ core/analyzer.py  calculate_news_weight(), count_word_frequency(), is_new marking
  ├─ core/data.py  detect_latest_new_titles_from_storage()
  ├─ ai/analyzer.py + config/ai_analysis_prompt.txt  LLM narrative report over rank timelines
  ├─ report/{html,generator}.py   HTML report
  └─ notification/{dispatcher,senders,splitter,renderer}.py  9 channels, byte-limited batching
mcp_server/server.py (fastmcp)  ~25 tools over the same SQLite files
```
Each run follows the same control flow: resolve the timeline period → collect → persist (upsert plus rank history) → filter (keyword or AI) → weight and sort → detect new items → render → dispatch → record the period execution.

## 3. Reusable components (all reimplemented, because of GPL)

### 3.1 Keyword DSL (`trendradar/core/frequency.py`)
- `_parse_word`, `load_frequency_words` and `matches_word_groups` implement the DSL.
- **Group structure:** groups are separated by blank lines in `frequency_words.txt`.
- **Prefixes:**
  - `+word` must be present (AND).
  - A plain word means "any of" (OR).
  - `!word` is a per-group exclusion.
  - `[GLOBAL_FILTER]` holds exclusions that override everything.
  - `@N` caps how many items are displayed.
  - `/regex/` is a regex, compiled with IGNORECASE.
  - `=> alias` sets the display name.
  - `[Group alias]` on the first line names the group.
- **Match order:**
  1. A global filter hit returns False.
  2. With no groups configured, every title matches.
  3. A filter word hit returns False.
  4. Otherwise, a group matches when all of its required words are present and any one of its normal words is present.
- **Our stage:** pre-triage gating for each lab or person watchlist, so we can drop noise before paying for an LLM call. One line of the DSL could look like `+OpenAI /o\d|gpt-?\d/ !stock tips`.
- **Adoption:** reimplement as a roughly 80-line pure function. **Effort: S.**

### 3.2 LLM interest scoring vs `min_score` (`ai/filter_pipeline.py`, `ai/filter.py`, `config/ai_filter/*.txt`)
- **Step 1, extract tags (`extract_tags`):** the LLM turns a free-text interests file into 5–20 tags of the form `{tag, description}`. Each description should name concrete entities, such as people, companies and products. The order of the tags sets their priority.
- **Step 2, classify (`classify_batch`):** titles are sent in batches of 200 with a 2-second gap between batches. The model returns `[{id, tag_id, score 0..1}]` and is told to *omit* items that match nothing. Each item gets one tag, and ties go to the higher-priority tag.
- **Step 3, threshold:** `convert_to_report_data` drops any item with `score < min_score` (default 0.7).
- **Incremental re-tagging:**
  - The interests file is hashed.
  - When the hash changes, `update_tags` asks the LLM for `{keep, add, remove, change_ratio}`.
  - If `change_ratio ≥ reclassify_threshold` (0.6), all tags are deprecated and everything is reclassified.
  - Otherwise only the changed tags are added or deprecated, and only the unmatched items are cleared.
- **Caching:** the `ai_filter_analyzed_news` table records every item that has been classified, including misses, keyed by `(interests_file, prompt_hash)`. Nothing is classified twice.
- **Our stage:** triage, with a cheap LLM in batches.
  - The tags map to our thesis and topic taxonomy.
  - `min_score` maps to our triage cut.
  - The "analysed ledger keyed by prompt hash" maps to triage idempotency and lets us re-run when the prompt version changes.
- **Effort: M.**

### 3.3 Heat formula (`core/analyzer.py::calculate_news_weight`)
For one title, `ranks` is every rank observed across crawls and platforms:
```
rank_weight      = mean(11 - min(r,10)) * 10        # 0..100
frequency_weight = min(count,10) * 10               # appearances
hotness_weight   = (#ranks <= rank_threshold)/len(ranks) * 100
total = 0.6*rank + 0.3*frequency + 0.1*hotness      # config weight.rank/frequency/hotness
```
- **What it does:** this is a deterministic, explainable score for "how hot is it". Cross-platform heat comes from aggregating the same keyword group across platforms (`convert_keyword_stats_to_platform_stats`). The analysis prompt calls five or more platforms "全网霸屏" ("dominating every platform").
- **Our stage:** score. These are candidate features for the logistic model: the number of sources mentioning a story (`count`), the best rank on HN, Reddit or HF trending, and the share of top-N appearances.
- **Effort: S.**

### 3.4 Rank timeline and "new" markers (`storage/schema.sql`, `sqlite_mixin.py::_save_news_data_impl`, `core/data.py`)
- **Tables:**
  - `news_items` holds `first_crawl_time`, `last_crawl_time` and `crawl_count`, with a unique index on `(url, platform_id) WHERE url != ''`.
  - `rank_history (news_item_id, rank, crawl_time)` gets one row per crawl, and a rank of 0 means the item fell off the list.
  - `title_changes` logs when a title is edited under the same URL.
- **New-item detection:** an item is new if it appears in the latest batch and its title is not in the set of titles whose `first_crawl_time < latest_time`. The first crawl of the day counts everything as new.
- **Prompt guidance:** the analysis prompt teaches the model how to read the timelines. A rank holding steady at 2 is "stable", not "surging". A sequence like `5→0→2` means the item "re-entered the list", which suggests new developments.
- **Our stage:** dedup/cluster, giving each story a `first_seen`, `last_seen` and `mention_count` time series, plus `is_new` for digests. **Effort: S.**

### 3.5 URL normalisation and GUID dedup (`utils/url.py::normalize_url`, `storage/rss_schema.sql`)
- **Normalisation:** `normalize_url` strips the common tracking parameters (`utm_*`, `ref`, `source`, `_t`, `timestamp`, `share_*`) and drops per-platform dynamic parameters (for example Weibo's `band_rank`). It then sorts the remaining parameters and removes the fragment.
- **RSS dedup:** RSS items carry two partial unique indexes, `(guid, feed_id) WHERE guid != ''` and `(url, feed_id)`, and the GUID is preferred.
- **Our stage:** ingest and dedup. We already need canonical URLs, so this is a checklist to compare against. It is weaker than a full canonicaliser, since it does not lowercase the host or resolve `rel=canonical`. **Effort: S.**

### 3.6 Push ledger (`period_executions`, `rss_push_records`, `config/timeline.yaml`)
- **Ledger table:** `period_executions(execution_date, period_key, action)` is UNIQUE, and `action` is either `analyze` or `push`. `has_period_executed` and `record_period_execution` gate any period marked `once: {push: true}`.
- **Report modes:** combined with `report_mode`, this gives three behaviours.
  - `incremental` pushes only the new items.
  - `current` pushes what is on the list now.
  - `daily` pushes an end-of-day summary.
- **Timeline presets:** `always_on` and `morning_evening` map weekdays to day plans and day plans to time windows.
- **Our stage:** route/alert caps and digests. We should use an `alert_ledger(story_id, audience, channel)` UNIQUE plus a `digest_runs(date, digest_key)` UNIQUE, which is the same idea at story granularity. **Effort: S.**

### 3.7 Notifier (`notification/dispatcher.py`, `senders.py`, `splitter.py`)
- **Channels:** nine channels, each with its own `send_to_*` function: Feishu, DingTalk, WeCom, Telegram, email, ntfy, Bark, Slack and a generic webhook.
- **Multiple accounts:** `_send_to_multi_accounts` supports several accounts per channel.
- **Message splitting:** `splitter.py` splits messages at line boundaries under a byte limit for each channel. The defaults are 4000, DingTalk 20000, Feishu 29000 and Bark 3600, and the footer is repeated in every batch.
- **Our stage:** alerting. We already have inbox notifications, so the part to borrow is the **byte-aware splitter**. For channel breadth, use Apprise (see changedetection.io.md). **Effort: S.**

### 3.8 MCP server (`mcp_server/server.py`, `tools/*.py`)
- **Framework:** built on fastmcp.
- **Resources:** platforms, rss_feeds, available_dates, keywords.
- **Tools (about 25), grouped:**
  - **Query:** `resolve_date_range` (natural-language dates go through this tool first), `get_latest_news`, `get_trending_topics`, `search_news`, `search_rss`, `get_news_by_date`.
  - **Analysis:** `analyze_topic_trend`, `analyze_data_insights`, `analyze_sentiment`, `find_related_news`, `compare_periods`, `aggregate_news`, `generate_summary_report`.
  - **Article reading:** `read_article` and `read_articles_batch`.
  - **Operations:** `trigger_crawl`, `sync_from_remote`, `get_system_status`.
  - **Notifications:** `get_notification_channels` and `send_notification`.
- **Patterns worth copying:**
  - A dedicated `resolve_date_range` tool, so the model never computes dates itself.
  - Separate read-only and side-effecting tools.
- **Our stage:** MCP out. **Effort: S** (design only).

## 4. Prompt and schema patterns
- **Classification output:** the classify prompt returns only matches, as `[{"id","tag_id","score"}]`. Short integer ids keep the output tokens small, and `json-repair` is applied before parsing.
- **Tag-extraction rules:** use 2–6 word tags whose descriptions list named entities, keep the order as priority, and cap the count at 5–20.
- **Tag-update rule:** the model returns `change_ratio` as a number, and code (not the LLM) decides between full and incremental re-tagging.
- **Analysis-prompt rules:** the prompt spells out how to read the data:
  - a rank of 0 means "off the list";
  - "high and flat" is not the same as "rising";
  - the time span of an item's appearances signals how long a topic lives;
  - divergence between the hot lists (crowd) and RSS (experts) is called out as an "arbitrage" signal.

  We could reuse this as a digest-agent instruction ("crowd vs expert divergence").

## 5. Pitfalls and anti-patterns
- **Brittle dedup key:** "new" is decided by **title string** within a platform, so a reworded title counts as a new story. We should use URL plus embedding clustering instead.
- **Arbitrary heat formula:** the 0.6/0.3/0.1 weights and the `11-min(r,10)` term are hand-set and never validated, so we should fit them.
- **Silent failures:** storage helpers catch everything and `print`, returning False or `{}`, so failures are silent.
- **Fragile dependency:** it relies on one third-party aggregator (NewsNow) and spoofs the User-Agent.
- **Oversized files:** `__main__.py` is 1.7k LOC and `report/html.py` is 3.2k LOC, with God-object orchestration.
- **Per-day SQLite sharding:** this makes cross-day queries such as `compare_periods` open many DB files. Postgres with time partitioning is better.
- **Thin scoring input:** the LLM scores titles only, with no body text, so precision is capped. Our triage should use the title plus the lead paragraph.

## 6. Licence
GPL-3.0 means **idea only**. Do not copy the code or the prompt text verbatim into our MIT/Apache repo. Everything in §3 is small enough to reimplement from this description.
