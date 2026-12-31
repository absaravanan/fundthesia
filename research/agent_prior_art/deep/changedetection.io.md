# changedetection.io (dgtlmoon/changedetection.io): code-level deep dive

## 1. Facts
- **Stars:** about 35.8k. **Last commit:** 2026-11-12 (`a624cc5`).
- **Licence:** **Apache-2.0** (LICENSE plus NOTICE). The NOTICE file says the *name and logo are not licensed*, so we can copy code with the NOTICE kept and must avoid the branding.
- **Language:** Python. The app is Flask with Socket.IO and gevent.
- **Dependencies:**
  - **Notifications:** apprise 2.2.0.
  - **Diffing:** diff_match_patch and stdlib difflib.
  - **Filtering and parsing:** lxml, elementpath (XPath 3), jsonpath-ng, jq, inscriptis (HTML to text), extruct and price-parser (for restock).
  - **Browsers:** selenium, pyppeteer-ng and Playwright, the last through a remote `PLAYWRIGHT_DRIVER_URL`.
  - **API and validation:** openapi-core and jsonschema.
  - **Other:** feedgen and rapidfuzz. LLM calls go through litellm, which is optional.
- **Storage:** a file-based datastore (`store/file_saving_datastore.py`). Each watch gets its own directory holding its JSON settings, a `history.txt` index of `timestamp,filename`, and compressed snapshots.

## 2. Architecture map
```
flask_app.py ticker_thread_check_time_launch_checks (l.1739): per-watch interval + jitter_seconds → queue
  └─ worker.py / worker_pool.py  async workers
       content_fetchers/{requests,playwright,puppeteer,webdriver_selenium}.py  (Fetcher base: run(), screenshot, browser_steps)
       processors/<name>/processor.py  perform_site_check.run_changedetection() → (changed, update_obj, text)
           text_json_diff (default) · restock_diff (price/stock) · image_ssim_diff · extract
       llm/evaluator.py evaluate_change (intent gate) → summarise_change (only if a notification will fire)
       notification_service.py + notification/handler.py → Apprise URLs, Jinja2 tokens
  api/ (REST /api/v1/*, OpenAPI)   blueprint/rss (per-watch/tag/global RSS out)   blueprint/mcp (/mcp/v1, tokens + OAuth)
  model/Watch.py (history, snapshots, unique-lines) · model/LLMSettings.py (budgets) · pluggy_interface.py (plugins)
```

## 3. Reusable components

### 3.1 Watch model and scheduler
- **Fields:** each watch has `url`, `processor`, `fetch_backend`, `time_between_check{weeks..seconds}` (or "use default"), `include_filters`, `subtractive_selectors`, `ignore_text`, `trigger_text`, `text_should_not_be_present`, `extract_text`, `check_unique_lines`, `notification_urls`, `tags[]` and `llm_intent`.
- **Override layers:** tags can override settings, so the precedence is global → tag → watch (`FilterConfig._get_merged_rules`).
- **Scheduler jitter:** the scheduler adds `jitter_seconds = uniform(-J, J)` to each watch's interval (l.1881).
- **Our stage:** a connector config for "lab pages" (careers, model cards, pricing, docs, policy pages). Copy the **global → tag → watch** override layering. **Effort: S.**

### 3.2 Change-detection core (`processors/text_json_diff/processor.py::run_changedetection` l.493)
**Pipeline:**
1. Compare the raw-document checksum with the previous one. If they match, raise `checksumFromPreviousCheckWasTheSame` and skip all parsing.
2. Run the type preprocessors: RSS, PDF (via pdftotext), JSON.
3. Apply `include_filters`. These can be CSS, `xpath:`/`xpath1:`, `json:` (jsonpath) or `jq:`, and ld+json blobs are matched as well.
4. Apply the subtractive selectors.
5. Convert HTML to text with inscriptis.
6. Build `text_for_checksuming`:
   - `strip_ignore_text` removes the ignored lines;
   - `extract_lines_containing` keeps only the lines that contain the given strings;
   - `extract_text` keeps only regex matches;
   - optional steps then dedupe and sort the lines.
7. Take the MD5 of that text. Whitespace can optionally be ignored.
8. Apply the **blocking rules**:
   - `trigger_text` is absent → blocked;
   - `text_should_not_be_present` is found → blocked;
   - custom `conditions` evaluated with json-logic.
9. If nothing blocked the change, `changed = previous_md5 != fetched_md5`.
10. Optional `check_unique_lines` (`Watch.lines_contain_something_unique_compared_to_history`): a change only counts if some line has never been seen in *any* past snapshot. This catches rotating banners and A/B content.

**Supporting pieces:**
- **Config hash (`FilterConfig.get_filter_config_hash`):** hashes the filter config, so editing filters forces reprocessing.
- **Regex syntax (`html_tools.strip_ignore_text` l.735):** plain substrings match case-insensitively, and Perl-style `/re/flags` is supported, including multiline matches that ignore whole spans of lines.
- **Diff rendering (`diff/__init__.py`):** `render_diff` runs difflib `unified_diff`, then a custom SequenceMatcher with junk set to whitespace. Word-level inline diffs use diff_match_patch with pluggable tokenizers (`words_and_html`, `natural_text`).

**Mapping:**
- **Our stage:** ingest, for a "page-diff" connector, and dedup, since a no-op change never becomes an event.
- **Adoption:** copy `strip_ignore_text`, the checksum ordering, unique-lines and the blocking-rule semantics (Apache, keep NOTICE).
- **Effort: M.**

### 3.3 Restock and price processor (`processors/restock_diff/processor.py`)
- **Extraction:** `get_itemprop_availability` runs `extruct` over json-ld, microdata, opengraph, microformat and dublincore, then jsonpath-searches for price and availability. It runs in a subprocess (`extract_itemprop_availability_safe`) because extruct is slow, about 800 ms. Duplicate prices are removed and `MoreThanOnePriceFound` is raised when several remain.
- **Thresholds:** `is_between(number, lower, upper)` drives the price-threshold alerts.
- **Our stage:** an analogous "pricing-page" processor, for example API $/Mtok on the labs' pricing pages, as a typed numeric change (old → new, percentage delta). Lab pricing pages rarely have schema.org markup, so take the *idea* of a typed-value processor with thresholds and not the extruct code. **Effort: M.**

### 3.4 LLM intent gate and change summary (`llm/evaluator.py`, `prompt_builder.py`, `response_parser.py`, `bm25_trim.py`)
- **`evaluate_change`:** called by the worker at l.519, after a deterministic change has been found.
  - The system prompt asks for `{"important": bool, "summary": str}`.
  - The instructions are strict:
    - be strict about matching;
    - pay attention to direction (removed vs added prices);
    - parse numbers explicitly and do not round;
    - reordering is not important;
    - multiple triggers are combined with OR;
    - "when uncertain prefer false and explain".
  - When `important=false` the worker sets `changed_detected=False`, so no notification goes out.
- **Fail-open parsing:** `parse_eval_response` treats unparseable output as *important*, so a broken model cannot silently suppress alerts.
- **Context trimming:** `bm25_trim.trim_to_relevant` uses BM25Okapi to pick the snapshot lines most relevant to the intent, up to 30k characters, and then **restores document order**.
- **Diff annotation:** `_annotate_moved_lines` re-marks lines that appear on both the `+` and `-` sides, and relative-time lines ("3 hours ago"), with `~`, which means moved or trivial.
- **Summary context:** `build_change_summary_prompt` *deliberately leaves the page snapshot out*. A code comment says the snapshot made the LLM report unchanged content as "changed", so only the in-diff context lines are sent.
- **Lazy summary:** the summary is computed only when a notification will actually fire (worker l.536).
- **Caching:**
  - Intent results are cached per watch under `sha256(intent||diff)` (`llm_evaluation_cache`, l.899).
  - Summaries are cached under `compute_summary_cache_key(diff, prompt)`.
  - Anthropic system-prompt caching is used through `_cached_system`.
- **Budgets:**
  - `LLMSettings.token_budget_month` is a global monthly cap.
  - `max_tokens_per_count_period` is a per-watch cap.
  - `budget_action` is either `skip_llm` (the default: the change is still detected without AI) or `skip_check`.
  - `_estimate_cost_usd` uses litellm's `cost_per_token`.
- **Our stage:** triage, budget and alerting.
  - The intent-gate prompt fits our "is this change on a lab page material?" triage.
  - The fail-open parse, the BM25 trimming and the moved-line annotation all transfer directly.
  - The budget model fits our €100 cap, with a global ledger plus a per-source cap and a degrade action.
- **Adoption:** copy (Apache). **Effort: S.**

### 3.5 Apprise notifications (`notification/handler.py`, `apprise_plugin/custom_handlers.py`)
- **Delivery:** Apprise gives 100+ channels from URL strings such as `slack://`, `tgram://`, `mailto://` and `discord://`.
- **Custom handlers:** they register `post://`, `get://`, `put://` and `delete://` generic HTTP schemas, working around Apprise's `@notify` decorator limits.
- **Templates:** notification bodies are Jinja2, with tokens such as `{{watch_url}}`, `{{diff_url}}`, `{{diff_added}}`, `{{triggered_text}}`, `{{llm_summary}}`, `{{llm_intent}}`, `{{current_snapshot}}` and `{{raw_diff}}`. Expensive tokens are computed only when the template refers to them (l.386, l.403).
- **Our stage:** alerting. Add `apprise` as a **dependency**, so users configure channel URLs and our inbox remains the primary channel. Also copy "compute a token only if the template uses it". **Effort: S.**

### 3.6 REST API, RSS out and MCP
- **REST API (OpenAPI):**
  - `/api/v1/watch` CRUD;
  - `/watch/<uuid>/history` and `/history/<ts>`;
  - `/watch/<uuid>/difference/<from>/<to>`;
  - `/api/v1/changes`, `/search`, `/tags`, `/import`, `/notifications`.
- **RSS feeds:** `blueprint/rss` serves per-watch, per-tag and global feeds.
- **MCP (`blueprint/mcp/tools.py`, `TOOLS` dict at l.1810):** about 33 tools. Each is declared as `(fn, READ_ONLY|WRITE, title, description, json_schema)`.
  - **Read tools:** `list_watches`, `get_watch`, `get_changes`, `get_diff`, `get_snapshot`, `list_snapshots`, `find_change`, `line_timeline`, `get_history`, `get_screenshot`.
  - **Write tools:** `create_watch`, `update_watch`, `recheck_watches`, `add_notification`, `delete_watch`.
  - **Access control:** per-area None/Read/Write permission grids for tokens and OAuth consent.
  - **Extensibility:** plugins add tools through `register_mcp_tools`.
- **Our stage:** MCP out. Copy the declaration style (a read/write flag on each tool and descriptions that say which question the tool answers) and the `line_timeline` and `find_change` ideas. **Effort: S.**

## 4. Prompt and schema patterns
- **Eval contract:** `{"important", "summary"}`, with the rules "the user's intent always wins" and "if important=false, explain what changed and why it does not match". These are short, strict rules that cut false positives.
- **Format-agnostic system prompt:** it covers only how to read a diff, and the user prompt owns the output format, so a user-supplied JSON format is not overridden.
- **Preview mode:** `{"found", "answer"}` lets the user check an intent against the live page before saving it. This could be a "test this watch rule" feature in our register agent.

## 5. Pitfalls and anti-patterns
- **Weak checksum:** MD5 over filtered text only says that something changed, not what.
- **Single-node state:** the file datastore and in-process gevent workers mean no horizontal scale and no Postgres.
- **Very large modules:** for example `tools.py` is 2.3k LOC, `Watch.py` 1.7k and `flask_app.py` handles ticker, auth and routes.
- **Version-pin churn:** the many browser drivers (pyppeteer, selenium, Playwright) need constant pin maintenance.
- **Fail-open trade-off:** the default `budget_action=skip_llm` means a run over budget becomes noisy rather than silent. That is the right choice for monitoring, but we need to expect it.

## 6. Sidecar vs reimplementing in Crawl4AI
**Sidecar option.** Run the official Docker image with a `sockpuppetbrowser` or Playwright container and register lab pages through `/api/v1/watch`. Changes can reach us in two ways:
- (a) an Apprise `jsons://ather/api/hooks/cd` webhook that carries `{{watch_uuid}}` and `{{diff_url}}`, after which our connector pulls `/difference/<from>/<to>`;
- (b) polling the RSS or `/api/v1/changes` feed.

Its advantages:
- **Pros:**
  - the UI comes free, including a visual selector, browser steps for cookie walls, and screenshots;
  - it is mature (filters, restock, unique lines);
  - it costs us zero code for diffing.
- **Cons:**
  - a second state store, outside Postgres, that is not covered by our as-of eval or our replay;
  - a second LLM budget, and its LLM must be disabled so that our triage owns the spend;
  - a second scheduler outside Procrastinate;
  - more operations work (two containers).

**Reimplement on Crawl4AI.** A `PageWatch` connector would:
1. fetch the page with Crawl4AI, which gives markdown plus a CSS/XPath `target_elements`;
2. apply our filters (`ignore_text`, `trigger_text`, unique lines);
3. compute `sha256(filtered_text)` and store a snapshot row in Postgres;
4. run `difflib.unified_diff` and the moved-line annotation;
5. emit a `RawItem(kind=page_change, diff, before/after)` into the normal triage path.

This is about 300–400 LOC, with the relevant helpers copied under Apache-2.0.

**Recommendation:** **reimplement on Crawl4AI.** We have about 20–50 lab pages, not thousands, and lineage, budget and eval must stay inside our pipeline. Keep the changedetection sidecar as a fallback only for pages that need interactive browser steps (login walls, heavy SPAs). If it is used, run it with LLM features off and deliver over a webhook. **Effort: M** to reimplement, **S** for the sidecar.

## 7. Licence
Apache-2.0 is **compatible with copying** into an MIT/Apache repo, provided we keep LICENSE and NOTICE attribution in the copied files and do not use the changedetection.io name or logo.
