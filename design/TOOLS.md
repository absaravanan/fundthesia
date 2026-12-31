# Tool catalog for the fund insights harness (draft v0.1, 2026-11-14)

**Review update (2026-11-15):** [REVIEW_V5.md](REVIEW_V5.md) records the gaps and changes. The [v5 execution contracts](ARCHITECTURE_V3.md#v5-execution-contracts-2026-11-15) govern recovery, time, budget, publication, config, evidence and evaluation where older text conflicts. Full v3 scope is preserved. Status claims below refer to upstream history unless verified in the target repo.

Companion to [HARNESS_ARCHITECTURE.md](HARNESS_ARCHITECTURE.md) §3.4 (tool plane). This is the concrete list of the 99 tools the agents can call (69 data and action tools; added in v0.2: 16 platform operations for connectors, workflows and schedules, 4 background-task tools and 10 pack-configuration tools). The deepagents filesystem tools (`ls`, `glob`, `grep`, `read_file`, `write_file`, `edit_file`) are not counted; on `/packs/` they read and draft pack config (§2.16): names, arguments, outputs, where the data comes from, who may call each one, and how results become evidence.

**Model:** the Trading-R1 terminal (Apache-2.0). It defines 68 tools in four families (`data`, `compute`, `web`, `core`), each a typed `ToolSpec` with a request model, an output model and a `Provenance`. Most tools are "deferred": only their names show until `load_tool` loads them. Every data call becomes an evidence record with an ID the dispatcher assigns. We copy that contract and change the catalog:
- **Kept:** `core` control tools, market data, filings, generic statistics, risk and returns.
- **Dropped:** derivatives, fixed income, LBO, three-statement models, technical indicators. A fund insights harness explains events; it does not price bonds.
- **Added:** knowledge graph, lab and people data, insight store, the rules engine, and operator actions with human approval.

---

## 1. The contract

```python
class ToolSpec:
    name: str              # wire id, underscores: "data_filings_text"
    display_name: str      # dotted path for catalogs and the Runs trace: "data.filings.text"
    family: Literal["core", "data", "kg", "insight", "compute", "web", "rules", "action",
                    "connector", "workflow", "schedule", "bg", "config"]
    tier: Literal["core", "deferred"]   # core = always visible; deferred = load_tool first
    description: str       # routing text, ≥ 30 chars, says when NOT to use it too
    request: type[BaseModel]
    output: type[Output]   # typed units (USD, %, MW, date); renderer hints
    read_only: bool        # False only for action tools and the write operations in connector/workflow/schedule
    async_: bool           # True: returns a run_id at once; progress via *_status or the Inbox
    evidence: bool         # True: a successful call is stored as an Evidence row
    as_of_aware: bool      # True: the Clock clamps every date argument
    trust_tiers: set[str]  # which agent tiers may see it: analyst, writer, operator
    provider: str          # "EDGAR via edgartools", "prices connector", "Postgres KG", ...
    cost: Literal["free", "metered", "paid"]
    cache_ttl: str | None  # gateway/tool cache: "1d", "6h", "immutable"
    concurrency_safe: bool
    tags: tuple[str, ...]

class Provenance(BaseModel):          # on every result (Trading-R1 contract/spec.py)
    source: str                       # "SEC EDGAR", "Lab A blog", "prices: benchmark panel"
    subject: str | None               # ticker, lab id, person id
    view: str | None                  # "10-Q 2026Q3 · item 7", "20d window"
    as_of: str                        # the as-of the result is valid for
    available_at: str | None          # when we could first have known it (point-in-time)
    method: str | None                # "as-filed XBRL", "computed: AR vs SOXX", "page diff"

class ToolError(Exception):           # expected, actionable failures
    code: str | None                  # "no_data", "rate_limited", "not_visible_as_of", ...
    retry: Literal["later", "never", "change_request"] | None
```

**Rules the dispatcher enforces** (not the prompt):

| Rule | How | From |
|---|---|---|
| **The harness owns IDs** | Each `evidence=True` call is written as `Evidence(id="ev-<sha256>", tool, args, output, inputs, provenance, run_id)`. The model only ever sees and cites IDs | Trading-R1 `runtime/evidence.py` (RC48) |
| **Values pass by reference** | Arguments may use `prev:ev-3f2a.ttm.revenue`. The dispatcher resolves it, so the model never re-types a number | Trading-R1 `prev:eN.path` |
| **The harness owns time** | `ClockMiddleware` clamps every date argument to `as_of`. A request for data published after `as_of` returns `ToolError(code="not_visible_as_of")` | TradingAgents `date_window`, RC1 |
| **Small visible surface** | Each agent sees the 9 `core` tools plus its always-loaded families (§3). Everything else is listed by name only and loaded with `load_tool`. Skills declare `requires_tools` and preload them | Trading-R1 deferred tier, OpenBB discovery |
| **Read vs write** | Only `action` tools and the write operations in `connector`, `workflow` and `schedule` have `read_only=False`. Those require the `operator` tier and go through `interrupt_on` or a deterministic route rule | anthropic FS, changedetection |
| **One spec, three surfaces** | Each spec is also served as a FastAPI route and (if read-only or allow-listed) an MCP tool, through the same policy layer: authz, tier, budget, approval, audit. An agent acting for a user can do no more than that user can in the UI ([ARCHITECTURE_V3.md](ARCHITECTURE_V3.md), Operations) | OpenBB, changedetection MCP |
| **Snippets are not evidence** | `web_search` results have `evidence=False`. Only `web_visit`, which sends the page through a reader agent, produces evidence | Trading-R1 prompt rule (RC49) |
| **Failures are typed** | `ToolError` carries a code and a retry hint. A missing value comes back as an abstention, never as 0 | Trading-R1, ai-hedge-fund |
| **Loop guard** | At most 3 calls per tool per run; a near-duplicate query gets a warning | Dexter (RC35) |
| **Large results are offloaded** | Results over N tokens are written to the run's file store, and the model gets a pointer. Compaction keeps pointers, never drops evidence | deepagents, Trading-R1 |
| **Data is browsable as files** | `/data/` mirrors every stage read-only (raw → items → extracted → evidence → insights, plus runs and Parquet snapshots). `read_file` on untrusted raw text returns reader output to analysts, not the text. Reading a file is not evidence; cite `ev-` IDs | ARCHITECTURE_V3.md, Data as files |

---

## 2. The catalog

Callers: **A** = analyst, **W** = writer (render helpers only), **O** = operator. Readers get no tools. Cache values are the default TTLs; anything resolved for a past `as_of` is immutable only with pinned input revisions, settings, scope and replay mode (v5 C3); date arguments alone are insufficient.

### 2.1 `core`: control (always visible, no evidence)

| Tool | Arguments | Returns | Callers |
|---|---|---|---|
| `update_plan` | `steps[]` with status | The plan, shown in the Runs trace | A, O |
| `load_tool` | `tools[]` (wire names) | Loaded and unknown names | A, O |
| `list_tools` | `family?`, `query?` | Names and one-line summaries of deferred tools | A, O |
| `load_skill` | `skill_id` | The skill's markdown; preloads its `requires_tools` | A |
| `evidence` | `ev_id`, `path?` | A stored record or one field of it (restores offloaded results) | A, W |
| `compose_citations` | `ev_ids[]` | Rendered footnotes (source, date) in house style | W |
| `task` | `agent_id`, `brief`, `evidence_pack?` | A sub-agent's structured return (deepagents) | A (orchestrator only) |
| `ask_user` | `question`, `options?` | The user's answer, via `interrupt()` and the Inbox | A (chat and deep dive only) |
| `calc` | `expression`, `values{}` (may hold `prev:` refs) | A number with units; safe arithmetic only, no code execution | A |

### 2.2 `data.market`: prices and benchmarks (prices connector)

| Tool | Arguments | Returns | Cache |
|---|---|---|---|
| `data_market_prices` | `tickers[]`, `start`, `end`, `field=close_adj` | Daily panel, split- and dividend-adjusted | 1d |
| `data_market_benchmark` | `ticker` | The benchmark mapped to this ticker (SOXX, QQQ, STOXX 600 Tech, …) per ARCHITECTURE §8.7 | immutable |
| `data_market_snapshot` | `tickers[]` | Last close, 1d/5d/20d move, 20d volatility, market cap | 1d |
| `data_market_calendar` | `tickers[]`, `days_ahead` | Earnings dates, ex-dates and index events; used to exclude ±1 day around earnings | 1d |

### 2.3 `data.filings`: SEC filings (edgartools, as-filed)

| Tool | Arguments | Returns | Cache |
|---|---|---|---|
| `data_filings_list` | `cik_or_ticker`, `forms[]?`, `since?` | Filings with form, filed date, accession and URL | 6h |
| `data_filings_text` | `accession`, `section?` (e.g. `item_7`, `risk_factors`) | Section text, sent through a `filing_reader`, which returns quoted facts | immutable |
| `data_filings_facts` | `ticker`, `concepts[]`, `periods` | As-filed XBRL facts with the filing they came from; restated values kept separate | immutable |
| `data_filings_8k_items` | `ticker`, `since` | 8-K items (1.01 material agreements, 2.02 results, 5.02 officer changes) | 6h |
| `data_filings_private_rounds` | `issuer_name`, `since` | Form D filings: amount sold, investors count, date (private labs) | 1d |
| `data_filings_s1_sections` | `issuer`, `sections[]` | S-1 and S-1/A sections: risk factors, MD&A, customer concentration | immutable |
| `data_filings_13f` (later pack) | `filer_cik`, `period` | Holdings by CUSIP and ticker, using the *filing* date | immutable |

### 2.4 `data.labs`: frontier lab and people sources (frontier pack connectors)

| Tool | Arguments | Returns | Provider | Cache |
|---|---|---|---|---|
| `data_labs_posts` | `lab_id`, `channel?` (blog, news, research), `since` | Official posts with URL and published time | RSS / crawl | 1h |
| `data_labs_model_cards` | `lab_id`, `since` | Model and system cards: model, date, evals, credited contributors | crawl + PDF | 6h |
| `data_labs_page_diff` | `lab_id`, `page` (pricing, changelog, team, careers) | New lines since the last snapshot, trivial changes marked | page_diff | 6h |
| `data_labs_jobs` | `lab_id`, `team?` | Open roles by team, and the change in 4 and 12 weeks | job boards | 1d |
| `data_labs_compute_contracts` | `lab_id?`, `counterparty?` | Contract ledger rows: MW, $, prepaid %, site, status, each field with a source | KPI job | 1d |
| `data_labs_kpis` | `lab_id`, `series[]` | Run-rate, funding, contracted GW, price per Mtok, release cadence; each point marked `reported` or `estimate` | KPI job | 1d |
| `data_papers_search` | `query?`, `authors[]?`, `since` | arXiv papers with S2/OpenAlex citation velocity | arXiv + S2 | 6h |
| `data_github_activity` | `org_or_repo`, `since` | Releases, star velocity, top committers | GitHub (ETag) | 6h |
| `data_hf_models` | `org`, `since` | New models, downloads, licence | HF Hub | 6h |
| `data_x_posts` | `handles[]`, `since` | Posts with engagement; tagged personal vs official | X API (`since_id`) | 1h |
| `data_openrouter_models` | `since?` | New models and providers, price per Mtok | OpenRouter | 6h |

### 2.5 `data.news`: corroboration (GDELT, news RSS)

| Tool | Arguments | Returns | Cache |
|---|---|---|---|
| `data_news_search` | `query`, `since`, `sources?` | Articles with outlet, time and URL; used for corroboration and lead time | 1h |
| `data_news_first_mainstream` | `story_id` | The first mainstream article's time, for the lead-time metric | 1h |

### 2.6 `kg`: fund knowledge graph (Postgres, bitemporal)

| Tool | Arguments | Returns | Callers |
|---|---|---|---|
| `kg_resolve` | `mention`, `kind?` (lab, person, issuer, ticker) | Candidate entities with IDs and confidence | A |
| `kg_entity` | `entity_id` | The entity card: identities, tier and the rule that made it key, channels, aliases | A |
| `kg_exposure_path` | `from_entity`, `to_ticker?` | Paths `lab → mechanism → ticker` with direction, weight, and whether each link is disclosed | A |
| `kg_positions` | `as_of` | The book: ticker, weight, theses (own book first) | A |
| `kg_thesis_state` | `thesis_id` | Pillars, conviction, invalidating risks, the last 12 weeks of pillar impacts | A |
| `kg_people_moves` | `lab_id?`, `since` | Joins, departures and new companies, each with evidence | A |
| `kg_lab_timeline` | `lab_id`, `since`, `types[]?` | Insights about a lab by type over time | A |
| `kg_related` | `entity_id`, `relation` (co_author, investor, supplier, customer) | Neighbours, with edge provenance | A |

### 2.7 `insight`: the insight store

| Tool | Arguments | Returns | Callers |
|---|---|---|---|
| `insight_search` | `query`, `entities[]?`, `types[]?`, `tier_min?`, `since` | Ranked insights (hybrid BM25 and embedding) | A |
| `insight_get` | `insight_id` | The full `Insight`, including why-flagged and the debate record | A, W |
| `insight_story` | `story_id` | Every item in a story, with its timeline and corroboration | A |
| `insight_followups` | `entity_id?`, `status?` | Open, confirmed, refuted or expired follow-ups and watched cruxes | A |
| `insight_decisions` | `type?`, `ticker?`, `settled_only` | Past forecasts with outcomes, filtered to `resolved_at ≤ as_of` | A |

### 2.8 `compute`: derived figures (pure code, no I/O, inputs by `prev:` reference)

| Tool | Arguments | Returns | Notes |
|---|---|---|---|
| `compute_abnormal_return` | `ticker`, `event_date`, `window` ([0,+1], 5d, 20d) | AR, CAR, `S_h = AR_h / σ20,t`, bucket | RC46; strictly forward; estimation window does not overlap the event |
| `compute_volatility` | `ticker`, `window` | Trailing volatility, using data up to `as_of` only | |
| `compute_factor_exposure` | `ticker`, `factors[]`, `window` | Betas to market, AI basket, semis, rates | Regression on the price panel |
| `compute_correlation` | `tickers[]`, `window` | Correlation matrix | |
| `compute_book_attribution` | `as_of`, `period` | P&L by position, theme and factor | Daily book review |
| `compute_exposure_by_theme` | `as_of` | Weight per theme and thesis, with change | Book page |
| `compute_kpi_delta` | `series`, `reported`, `estimate` | Percentage difference between a reported value and the last press estimate | KPI alerts |
| `compute_novelty` | `text_or_ev_id`, `window=90d` | 1 − max cosine similarity to recent insights | Feature for scoring |
| `compute_corroboration` | `story_id` | Independent source count (same outlet group counts once) | Feature for scoring |
| `compute_trend_z` | `theme`, `labs[]?` | 4-week sum vs 12-week baseline z, number of labs | Theme radar |
| `compute_model_compare` | `model_a`, `model_b`, `eval_suite` | Score deltas on our evals, cost per Mtok, context, licence | AI-team cards |
| `compute_statistics` | `values` (by ref), `kind` (describe, regress, spearman, permutation) | Statistics with CIs | Scorecards |

### 2.9 `web`: open web (untrusted)

| Tool | Arguments | Returns | Evidence |
|---|---|---|---|
| `web_search` | `query`, `since?` | Titles, URLs, snippets | **No.** A snippet is not evidence |
| `web_visit` | `url` | Facts with verbatim quotes, extracted by a `page_reader` with no tools, then quote-checked | Yes |

Both go through the URL allow-list and robots rules. Raw page text never reaches an analyst, only the reader's capped JSON.

### 2.10 `rules`: the scoring engine (ZEN, read-only)

| Tool | Arguments | Returns | Callers |
|---|---|---|---|
| `rules_explain` | `insight_id` | The stored trace: gates, materiality row with its rationale, features, routing row, `score_version` | A (chat: "why was this flagged?") |
| `rules_simulate` | `insight_id`, `overrides{}` | The tier and route if one input changed, e.g. corroboration 1 → 3. Never written back | A (harness owner, trials) |

### 2.11 `action`: side effects (operator tier, human approval or route rule)

| Tool | Arguments | Effect | Gate |
|---|---|---|---|
| `action_publish_insight` | `draft_id` | Publishes after T3–T4 pass | Route rule; HITL for deep-dive memos |
| `action_notify` | `insight_id`, `audience`, `channel` | Sends through Inbox or Apprise, idempotent on `(story, audience, rule, period)` | Route rule and caps |
| `action_create_watch` | `crux` or `condition`, `due_at?` | Creates a watch condition | User confirmation in chat |
| `action_request_deep_dive` | `insight_id` or `question` | Starts a deep-dive run | Budget check |
| `action_register_write` | `op` (add_person, add_channel, merge_identity, retire), `evidence[]` | Changes the register; written to the append-only changelog | HITL on merges; others by the register agent's caps |
| `action_mute` | `scope` (lab, type, person), `audience`, `until?` | Adds a mute rule | User only |
| `action_start_trial` | `hypothesis`, `config` | Adds a trial row; code decides the verdict | Harness owner |

### 2.12 `connector`: source connectors (platform operation, P3)

Agents **trigger** connector runs; they never read a connector's raw output. New data lands in `raw_items` → evidence and is read through the `data.*` tools.

| Tool | Arguments | Returns / effect | Callers | Gate |
|---|---|---|---|---|
| `connector_list` | `type?`, `pack?` | Sources with type, schedule, last success, lag, health | A, O | – |
| `connector_status` | `source_id` | Cursor, last run, items fetched, errors, DLQ count, rate-limit state | A, O | – |
| `connector_run` | `source_id`, `since?`, `until?` (backfill) | **Async.** Enqueues a run, returns `run_id` | O | Budget check; HITL for backfills over N days |
| `connector_test` | `source_config` | Dry run: capability check + a sample of normalised items, nothing written | O | – |

### 2.13 `workflow`: pipeline presets (platform operation)

| Tool | Arguments | Returns / effect | Callers | Gate |
|---|---|---|---|---|
| `workflow_list` | `pack?` | Presets with steps, last run, and schedule | A, O | – |
| `workflow_run` | `preset`, `params{}`, `clock` (`live` or `replay(window)`) | **Async.** Starts a LangGraph run, returns `run_id` | O | Budget check |
| `workflow_status` | `run_id` | Run status and per-step status, items, cost, errors, pending approvals | A, O | – |
| `workflow_cancel` | `run_id` | Cancels a running workflow | O | HITL |
| `workflow_resume` | `run_id`, `approval?` | Resumes from the Postgres checkpoint, or answers a pending `interrupt` | O | HITL (a user must approve) |

### 2.14 `schedule`: cron schedules (platform operation, P1)

| Tool | Arguments | Returns / effect | Callers | Gate |
|---|---|---|---|---|
| `schedule_list` | `target_kind?` | Schedules with cron, next fire, last status, success rate | A, O | – |
| `schedule_history` | `schedule_id?`, `since`, `status?` | `schedule_runs` with linked `workflow_run_id`, cost, error | A, O | – |
| `schedule_create` | `cron`, `tz`, `target_kind`, `target`, `catchup`, `retry`, `timeout_s`, `notify` | Creates a schedule | O | HITL |
| `schedule_update` | `schedule_id`, `changes{}` | Changes a schedule | O | HITL |
| `schedule_pause` / `schedule_resume` | `schedule_id` | Pauses or resumes | O | HITL for pause |
| `schedule_run_now` | `schedule_id` | **Async.** Fires once now, returns `run_id` | O | Budget check |

### 2.15 `bg`: background tasks (non-blocking; result injected into the conversation)

The agent spawns, keeps working, and gets a `task-notification` message when each task finishes, mid-turn or as a new turn on an idle thread. All `async_` tools above report back the same way. Design: [ARCHITECTURE_V3.md](ARCHITECTURE_V3.md), Background tasks.

| Tool | Arguments | Returns / effect | Callers | Gate |
|---|---|---|---|---|
| `bg_spawn` | `kind` (tool, workflow, agent, cmd), `target`, `args{}`, `timeout_s?`, `label?` | **Returns at once:** `task_id`, `status=queued`. The result arrives later as a notification | A (tool, agent), O (all kinds) | Budget and concurrency caps; `cmd`: sandbox + allow-list + HITL |
| `bg_list` | `status?` | This thread's tasks: label, kind, status, elapsed, cost | A, O | – |
| `bg_output` | `task_id`, `path?`, `tail?` | Full output or one part of it (stdout tail for `cmd`); untrusted output goes through a reader | A, O | – |
| `bg_cancel` | `task_id` | Cancels a queued or running task | A (own tasks), O | – |

### 2.16 `config`: domain packs as configuration

Packs (what is tracked, read, scored and reported) are versioned rows in `config_objects`, also shown to agents as files under `/packs/`. Editing a file there creates a draft, exactly like `config_propose`. Design: [ARCHITECTURE_V3.md](ARCHITECTURE_V3.md), Packs as configuration.

| Tool | Arguments | Returns / effect | Callers | Gate |
|---|---|---|---|---|
| `config_list` | `pack?`, `kind?`, `status?` | Objects with key, active version, status, last change | A, O | – |
| `config_get` | `pack`, `kind`, `key`, `version?` | The object body and its front-matter | A, O | – |
| `config_search` | `query`, `pack?`, `kind?` | Matching objects (full-text + pgvector) with snippets | A, O | – |
| `config_diff` | `pack`, `kind`, `key`, `from`, `to` (version or draft) | Unified diff | A, O | – |
| `config_propose` | `pack`, `kind`, `key`, `body`, `note` | Validates against the kind's schema (rules compile-checked by ZEN) and saves a **draft** | O | – |
| `config_test` | `draft_ids[]`, `sample?` | **Async-capable.** Dry run: `connector_test` for sources; replay extraction and scoring for prompts, insight types and rules, with the before/after difference | O | Budget check |
| `config_publish` | `draft_ids[]`, `mode` (shadow or active) | Makes drafts live | O | HITL; eval gate for packs with a gold set |
| `config_rollback` | `pack`, `kind`, `key`, `version` | Reactivates an earlier version | O | HITL |
| `pack_create` | `name`, `from_pack?` | A new empty or cloned pack, status draft | O | HITL |
| `pack_export` | `pack` | Writes the pack in seed layout for review in git | O | – |

Never configurable from these tools: policy layer, trust tiers, verifier gates, reader isolation, budget hard caps.

---

## 3. Who gets which tools

| Agent | Families (always loaded) | Deferred, loaded per task |
|---|---|---|
| Readers (`filing_reader`, `page_reader`, `post_reader`, …) | **None** | None |
| `orchestrator` (chat, deep dive) | `core`, `insight`, `kg_resolve`, `kg_entity`, `bg` (no `cmd`) | Any read family through `load_tool`, plus `connector_list/status`, `workflow_list/status`, `schedule_list/history` |
| `ops_operator` (supervisor's operator sub-agent) | `core`, `connector`, `workflow`, `schedule`, `bg` | – (all writes behind HITL) |
| `pack_builder` (create or change a pack) | `core`, `config`, `connector_test`, `bg`, `/packs/` mount (read-write → drafts) | `insight_search`, `kg_resolve` |
| All other analysts | `/packs/` mount read-only | `config_search` |
| `exposure_analyst` | `core`, `kg` | `data_market_snapshot`, `compute_factor_exposure` |
| `fundamentals_analyst` | `core`, `data.filings` | `compute_kpi_delta`, `calc` |
| `market_analyst` | `core`, `data.market`, `compute_abnormal_return`, `compute_volatility` | `compute_factor_exposure`, `compute_correlation` |
| `thesis_analyst` | `core`, `kg_thesis_state`, `insight` | `insight_decisions` |
| Frontier domain analyst (pack) | `core`, `data.labs`, `kg_people_moves`, `kg_lab_timeline` | `data_papers_search`, `data_github_activity`, `data_x_posts` |
| `bull_analyst`, `bear_analyst` | `evidence` on the frozen pack | At most N fetches from read families; each fetched item is shared with the other side |
| `debate_judge`, `grader`, `risk_reviewer` | `evidence` only | None |
| Writers (`alert_writer`, `note_writer`, `memo_writer`) | `evidence`, `compose_citations` | None |
| `register_agent` | `core`, `kg`, `data.labs` | `action_register_write` |
| Workflow steps (no agent) | Call the same handlers directly as Python functions | n/a |

---

## 4. Skills and the tools they need

Each skill is markdown with front-matter that declares `requires_tools`, as in Trading-R1's `skills/*/SKILL.md`. Loading the skill preloads them.

| Skill | `requires_tools` |
|---|---|
| `morning-note` | `insight_search`, `kg_positions`, `data_market_snapshot`, `data_market_calendar`, `compose_citations` |
| `book-review` | `kg_positions`, `compute_book_attribution`, `compute_exposure_by_theme`, `insight_search` |
| `thesis-review` | `kg_thesis_state`, `insight_search`, `insight_decisions`, `insight_followups` |
| `event-study` | `data_market_prices`, `data_market_benchmark`, `compute_abnormal_return`, `compute_statistics` |
| `lab-deep-dive` | `kg_entity`, `kg_lab_timeline`, `kg_people_moves`, `data_labs_kpis`, `data_labs_compute_contracts`, `data_filings_private_rounds`, `kg_exposure_path` |
| `compute-deal-check` | `data_filings_8k_items`, `data_filings_text`, `data_labs_compute_contracts`, `kg_exposure_path`, `compute_abnormal_return` |
| `talent-move-check` | `kg_people_moves`, `kg_entity`, `data_x_posts`, `data_papers_search`, `data_news_search` |
| `model-release-check` (AI team) | `data_labs_model_cards`, `data_hf_models`, `data_openrouter_models`, `compute_model_compare` |
| `why-flagged` (chat) | `insight_get`, `rules_explain` |

---

## 5. Example: one deep-dive step as the Runs trace shows it

```
update_plan              3 steps                                          –
kg_resolve               "Lab A"                    → lab:lab-a           4 ms
data_filings_8k_items    DCOP since 2026-11-01      → ev-1a2b  1 row      310 ms  EDGAR
data_filings_text        accession …, item_1_01     → ev-9c04  4 facts    1.2 s   EDGAR → filing_reader
kg_exposure_path         lab-a → ?                  → ev-5e77  2 paths    6 ms
compute_abnormal_return  DCOP, prev:ev-1a2b.filed, 20d → ev-c310  S=+1.1σ 40 ms
calc                     prev:ev-9c04.prepaid / prev:ev-9c04.total → ev-d2f0  23%   1 ms
```

Each line is one `Evidence` row. The UI's Runs page and evidence drawer read the same rows (see [UI_DESIGN.md](UI_DESIGN.md) §4.11 and §4.2), so a figure in a memo traces back to the call that produced it.

---

## 6. Build notes

- **Where:** `backend/services/agents_v2/tools/{core,data,kg,insight,compute,web,rules,action,connector,workflow,schedule}/`, one module per tool, each exporting a `SPEC`. A registry collects them and builds the LangChain tool list per AgentSpec. The same registry generates the FastAPI routes (`as_route()`) and MCP tools (`as_mcp()`).
- **Config** (`config`, `pack_*`, `ConfigBackend` for `/packs/`) lives in `backend/services/config/` and ships with H1, together with the refactor of the frontier steps into generic, config-driven steps.
- **Platform operations** (`connector`, `workflow`, `schedule`) wrap the built `services/connectors/` and `services/scheduler/` and the new `services/workflow/`. They ship with H1 (workflow engine), so the UI and agents get them at the same time.
- **Copied from Trading-R1** with its NOTICE (Apache-2.0): the `ToolSpec` / `Provenance` / `ToolError` contract shape, the evidence store with `prev:` references and pointer-on-compaction, `load_tool` / `load_skill`, and the grounding prompt rules. We do not use its paid data API or its finance-model tools.
- **MCP out:** the read-only `insight`, `kg` and `rules_explain` tools are also exposed on the frontier MCP server (ARCHITECTURE §4.10), with the same schemas.
- **Tests:** every tool has an offline fixture, a schema test, an as-of test (asking for the future returns `not_visible_as_of`) and, for compute tools, a known-answer test.
- **Build order:** `core`, `insight`, `evidence` and `kg` read tools ship with H4. `data.filings` and `data.market` with H3. `compute` with H3–H5. `action` with H5. `data.labs` with the frontier pack (H7). `rules` with the ZEN adapter (H2).
