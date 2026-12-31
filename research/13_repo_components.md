# Reusable components from 19 popular repos: code-level deep dive (2026-11-13)

**Method.** Each repo was shallow-cloned and read at code level; nothing was run. The per-repo notes in [agent_prior_art/deep/](agent_prior_art/deep/) give file paths, mechanics, pitfalls and licence for each one. This file is the catalogue. ARCHITECTURE §5b maps it onto the design.

**Repos read:**

| Group | Repos |
|---|---|
| Decision engines | TradingAgents (~122k★), ai-hedge-fund (~65k★), Vibe-Trading (~38k★) |
| Digest and alert bots | TrendRadar (~64k★), daily_stock_analysis (~71k★), changedetection.io (~36k★) |
| Vendor templates | anthropics/financial-services (~41k★), Dexter (~28k★), OpenAI financial_research_agent, Google ADK financial-advisor |
| Research and citation | GPT-Researcher (~31k★), open_deep_research (~13k★), paper-qa (~10k★), deepagents (~31k★) |
| Quant, data, relevance | RD-Agent (~15k★), FinRobot (~8k★), edgartools (~3k★), zotero-arxiv-daily (~6k★), OpenBB (~75k★) |
| RL reasoning model (added 2026-11-13) | Trading-R1 (674★; paper [arXiv 2509.11420](https://arxiv.org/abs/2509.11420)): **the repo ships only a generic research terminal.** No training, reward or label code, no weights, and no published dataset. Components RC46–RC51. |

**Licence rules for our public repo:**

| Licence | Repos | What we may do |
|---|---|---|
| Apache-2.0 | TradingAgents, financial-services, ADK, GPT-Researcher, paper-qa, changedetection.io, FinRobot | Copy code; attribution and NOTICE required |
| MIT | ai-hedge-fund, Vibe-Trading, daily_stock_analysis, OpenAI SDK, open_deep_research, deepagents, edgartools | Copy code |
| No LICENSE file (README claims MIT) | Dexter | Ideas only; reimplement |
| GPL-3.0 / AGPL | TrendRadar (GPL-3.0), zotero-arxiv-daily (AGPL) | Ideas only; never copy code |

**Adopt modes:**
- **dep**: add as a dependency.
- **copy**: vendor the code with attribution.
- **re**: reimplement the idea.

**Priority:** P0 means needed for the first release; P1 means clearly useful; P2 is stretch.

## Catalogue

### Ingest and as-of correctness
| # | Component | Source (path) | Mode | Our stage | Effort | Pri |
|---|---|---|---|---|---|---|
| RC1 | **As-of date guard.** `as_of()` clamps any date the model supplies to the run date and normalises the date format. `in_window` uses half-open UTC windows. Undated items are dropped in historical runs. `coverage_gap()` returns "source X unavailable for a..b, which is not evidence of absence" instead of an empty list. | TradingAgents `dataflows/date_window.py`, `agents/tools.py` | copy | ingest, as-of replay, agent tools, digests | S | **P0** |
| RC2 | **As-filed EDGAR facts.** Use the latest filing on or before the as-of date, so a restatement only counts from its filing date. | TradingAgents `sec_edgar._as_of` | copy | EDGAR connector, replay | S | **P0** |
| RC3 | **edgartools as a dependency.** Covers the live filings feed, 8-K item parsing, S-1/DRS, **Form D** (private labs file only this), Form 4, XBRL, ticker↔CIK lookup and MCP. Set `EDGAR_IDENTITY` on every worker, or it blocks on an interactive prompt. The 9 req/s limit is per process, so split it across workers. | edgartools v6.1 | dep (pin) | EDGAR connector, register (CIK) | S | **P0** |
| RC4 | **Page-diff mechanics.** Skip when the raw checksum is unchanged. Ignore, trigger and "must not be present" text rules. A **"line never seen before"** check against the page's whole history. Mark moved lines and relative-time lines ("3 hours ago") with `~` so they count as trivial. | changedetection.io `processors/text_json_diff/processor.py` | re (on Crawl4AI) | `page_diff` connector (pricing, careers, Anthropic news) | M | P1 |
| RC5 | **Search-provider fallback.** Several API keys per provider, each with an error count, falling through to the next provider when results are empty. A hard date filter drops undated results. | daily_stock_analysis `search_service.py` | copy | deep-dive web-search tool | S–M | P1 |
| RC6 | **Vendor router with typed errors.** Each source has an explicit fallback chain. Rate-limited, unavailable and empty are separate error types. | TradingAgents `dataflows/router.py` | re | connector framework (already similar) | S | P2 |

### Triage
| # | Component | Source | Mode | Our stage | Effort | Pri |
|---|---|---|---|---|---|---|
| RC7 | **LLM intent gate.** Returns `{important, summary}`, and **unparseable output counts as important**, so a broken model cannot hide alerts. Context is BM25-trimmed to 30k characters with document order restored. Results are cached on sha256(intent‖diff). A summary is written only if a notification will fire. Budget: a monthly cap plus a per-watch cap, with `skip_llm` fallback. | changedetection.io `llm/evaluator.py`, `bm25_trim.py`, `LLMSettings.py` | copy | triage of page diffs; budget guard | S | **P0** |
| RC8 | **BM25 lexical pre-filter.** Keep chunks scoring at least 0.5 × the best score. It beat embeddings 14–6–8 (wins–losses–ties) in the repo's own benchmark and needs no API call. | GPT-Researcher `context/lexical.py` | copy | pre-filter before triage; context packing for deep dives | S | P1 |
| RC9 | **Interest-tag triage.** The LLM extracts tags from an interests file, then scores titles in batches of 200 against `min_score` 0.7. A ledger keyed on the prompt hash avoids re-scoring. When the tags change, items are re-tagged in full or incrementally depending on `change_ratio`. | TrendRadar `ai/filter_pipeline.py` | re (GPL) | triage when theses or exposure themes change | M | P2 |

### Extract, verify and provenance
| # | Component | Source | Mode | Our stage | Effort | Pri |
|---|---|---|---|---|---|---|
| RC10 | **Locked-down untrusted reader.** No tools, no write access, no connectors. Output must be JSON with length caps. *Our change:* their character allowlist would break verbatim quotes, so we check each quote as an exact substring of the stored raw text instead. | financial-services `subagents/transcript-reader.yaml`, `sector-reader.yaml` | copy | triage, extract (C12) | S | **P0** |
| RC11 | **Evidence-ID citation contract.** Writers may cite only IDs from the evidence set, never raw numbers or URLs. Code renders the values and the bibliography and **strips any ID not in the set**. paper-qa uses keys of the form `pqac-xxxxxxxx`, which we would replace with `ev-<hash>`. | FinRobot (whitelist prompt block, renderer); paper-qa `utils.get_citation_ids`, `populate_formatted_answers_and_bib_from_raw_answer` | copy | extract → digests, chat, deep dive | S | **P0** |
| RC12 | **Number-drift check.** Each number in LLM prose is compared with the nearest computed or quoted value. Within 1% it passes; within 10% it is flagged for review; anything further is treated as fabricated and redacted. *Fix needed:* the source parser misreads "150bps" as 1.5e11. | FinRobot `operators/report_drift.py`; financial-services `extract_numbers.py` | copy + fix | verify for digests and alerts | S | **P0** |
| RC13 | **Typed verifier.** Receives the allowed URL list and a research cutoff. Returns issues typed `unsupported`, `contradicted`, `stale_or_unreleased` or `other`. The writer gets one revision, then the item fails. *Our change:* the URL and date checks move into code; the LLM judges only support and contradiction. | OpenAI `financial_research_agent` verifier | copy | cross-family judge in verify; digest QA | S | **P0** |
| RC14 | **Abstain on failure.** Data errors fail loudly. LLM or parse failures make the signal abstain, and it is left out of the blend. | ai-hedge-fund `signals/llm_agent.py` | copy | extract → score (a missing feature is not a zero) | S | P0 |
| RC15 | **Truncated-reply handling.** If `finish_reason=length`, the reply is incomplete and its tool calls are never run. A stream with no finish reason is an error. Repeated finish chunks from OpenRouter are cleaned up. | Vibe-Trading LLM client | copy | LLM gateway | S | **P0** |
| RC16 | **Insight schema additions:** `one_sentence`, `time_sensitivity` (intraday / days / weeks), audience-split advice, `data_limitations`, and `guardrail_reason` with the raw value kept next to the adjusted one. | daily_stock_analysis decision schema | re | `Insight` schema | S | P1 |
| RC17 | **Provenance badge on every number:** `computed` (from code, with a source ID) or `quoted` (verbatim). No number may come from the LLM unlabelled. | FinRobot `ToolCard.tsx` and the canonical-data contract | re | UI, digests | S | P1 |

### Score, calibration and memory
| # | Component | Source | Mode | Our stage | Effort | Pri |
|---|---|---|---|---|---|---|
| RC18 | **Seed-similarity baseline.** Score = mean cosine similarity to the seed set, each seed weighted by 1/(1+log10(rank+1)) where rank orders seeds by recency, then normalised and multiplied by 10. *Our changes:* cache embeddings in pgvector, and compare the mean against max and top-k variants. | zotero-arxiv-daily | re (AGPL) | C13 baseline | S | P1 |
| RC19 | **Decision log settled after a holding window.** Each entry gets `resolution_date` and realised alpha. When an agent reads lessons, they are filtered as-of, so no lesson from the future leaks in. | TradingAgents `memory/log.py`, `settlement.py`, `reflection.py` | copy | D4 follow-ups, D8 forecast grading, "what we got wrong" digest section | M | P1 |
| RC20 | **Direction calibration.** A ±2% neutral band (*superseded by RC46*, which scales the neutral zone by volatility); direction accuracy excludes neutral outcomes; a calibration factor clamped to 0.5–1.5 applies only after 30 or more samples. | daily_stock_analysis backtest module | copy | G8 calibration report | M | P1 |
| RC21 | **Reweighting by t-stat.** A source's weight multiplier comes from its t-stat, with a floor and a cap. | ai-hedge-fund `scorecard/` | re | C14 decay watch | M | P2 |
| RC22 | **Trial ledger.** Each change to τ, features or prompts is logged as hypothesis → experiment → feedback. **Pass or fail is decided by code** (CI threshold against the baseline), never by the LLM, which is the opposite of RD-Agent. If routing between experiments is needed, use a Beta-Thompson bandit. The trial count also feeds multiple-testing corrections. | RD-Agent trace / feedback / knowledge base | re | score calibration, §8 | S | P1 |
| RC23 | **Blind prompts.** Ticker and dates are withheld, and values become indices or percentiles. | ai-hedge-fund blind mode | re | §8.6 anonymisation ablation | M | P1 |
| RC24 | **Run card.** States whether the eval window overlaps each model's training window, and cites each metric against a hashed results file. | Vibe-Trading `run_card` | re | eval reports, A15 fingerprint | S | P1 |

### Route, alert and audit
| # | Component | Source | Mode | Our stage | Effort | Pri |
|---|---|---|---|---|---|---|
| RC25 | **Story timeline and send ledger.** Per-story rank history and first/last-seen counts with new-item detection. Heat = 0.6 rank + 0.3 frequency + 0.1 hotness, used only as a diagnostic. A send ledger with a UNIQUE key blocks re-sends. | TrendRadar storage and push records | re (GPL) | stories, alert idempotency | S | **P0** |
| RC26 | **"Nothing material" sentinel.** A `HEARTBEAT_OK`-style value makes "no news" a valid output. Adds a 24-hour duplicate guard, active hours and error backoff. | Dexter `src/cron` | re | alerts, digests (no filler) | S | P0 |
| RC27 | **Shrink-only limits.** Caps can only reduce what is sent, and every clamp is logged as an audit event. | ai-hedge-fund `risk/limits.py` | copy | alert caps, suppression log | S | P1 |
| RC28 | **Hash-chained ledger.** Each row stores sha256(prev_hash ‖ row) for frozen forward-test alerts and the audit log, which makes the forward test tamper-evident. | ai-hedge-fund paper ledger | copy | `frozen_alerts`, `audit_log` | S–M | P1 |
| RC29 | **Apprise** for email, Slack and other channels. | changedetection.io, TrendRadar | dep | A7 | S | P2 |

### Agents: digests, deep dive, chat
| # | Component | Source | Mode | Our stage | Effort | Pri |
|---|---|---|---|---|---|---|
| RC30 | **Morning-note template.** Sections: Top Call; overnight developments, each with "our take"; today's events; ideas, each with "what would make this wrong". "No news" is a valid note. | financial-services `morning-note` skill | copy | D2 PM digest structure | S | **P0** |
| RC31 | **Thesis-tracker format.** Each thesis has pillars and invalidating risks. Its update log records the impact on each pillar (strengthen / weaken / neutral) plus a conviction level, and the thesis has a scorecard. | financial-services `thesis-tracker` skill | copy | `theses.yaml`, `insight_theses`, D9 | S | **P0** |
| RC32 | **deepagents as the host for digest, deep-dive and chat agents.** `task` sub-agents can return structured output. `CompositeBackend` keeps scratch files in state and memory in the store. `interrupt_on` provides human-in-the-loop pauses, and `RubricMiddleware` provides a grader loop. *Caveats:* the todo tool has been off by default since 0.7, so enable it explicitly. Prompt caching only works with direct Anthropic models, so we need our own `cache_control` middleware for OpenRouter. | langchain-ai/deepagents v0.7.37 | dep | agent runtime on LangGraph 1.0 | S–M | P1 |
| RC33 | **Supervisor with parallel researchers.** Writes a research brief, gives researchers a `think_tool`, caps the number of concurrent researchers, and compresses results at two levels. *Fix needed:* an `or True` in an `except` branch means any researcher error silently ends the research phase. | open_deep_research `deep_researcher.py` | copy + fix | deep-dive agent | M | P1 |
| RC34 | **Scored-summary contexts.** Each chunk returns a summary and a 0–10 relevance score. Keep the top 5 and drop anything below 1. **If nothing survives, refuse without calling the LLM.** | paper-qa `core._map_fxn_summary`, `Settings.context_serializer` | copy | deep dive, AI-team Q&A, chat | S | P1 |
| RC35 | **Loop control.** At most 3 calls per tool. Warn when a query is 70% similar to an earlier one (by shared words). Every step goes to a JSONL scratchpad. Each analyst subgraph has a bounded number of tool rounds. | Dexter; TradingAgents analyst subgraphs | re | chat, deep dive | S | P1 |
| RC36 | **Three-layer context compaction.** Cap single tool results, then clear old results, then summarise into 9 sections that must preserve every number. | Dexter | re | chat | M | P2 |
| RC37 | **Prefetch before writing.** Deterministic data (prices, KPI series) is fetched before any agent writes. Swarm presets are YAML task graphs. | Vibe-Trading swarm presets | re | digest agents receive a prefetched data pack | S | P1 |

### Evaluation
| # | Component | Source | Mode | Our stage | Effort | Pri |
|---|---|---|---|---|---|---|
| RC38 | **Rubric judge.** Each case has atomic correctness criteria and contradiction criteria. Any contradiction scores 0; otherwise the score is the fraction of criteria passed. Sampling is seeded and stratified by type. | Dexter `src/evals` | re | §8.2 extraction, digest evals (MLflow) | S | **P0** |
| RC39 | **Groundedness evaluator.** The judge labels each claim grounded or not and reports the grounded fraction, plus 1–5 quality dimensions and a pairwise comparison. | open_deep_research `tests/evaluators.py` | copy | digest and deep-dive evals | S–M | P1 |
| RC40 | **Trajectory eval format.** JSON cases with the expected tool-call order and a response-overlap threshold of 0.7, run 5 times each. *Caveat:* their own cases only test the canned intro. | ADK financial-advisor `eval/` | re | agent regression (CI) | S–M | P2 |

### LLM gateway, budget and MCP out
| # | Component | Source | Mode | Our stage | Effort | Pri |
|---|---|---|---|---|---|---|
| RC41 | **Response cache.** Keyed on (agent, model, prompt), and it doubles as the audit record. **Prompts carry no dates or run IDs**, so identical inputs hit the cache. | ai-hedge-fund `llm/cache.py` | copy | A14 | S | **P0** |
| RC42 | **Cost metering.** Use OpenRouter's `usage.cost` first. Fall back to token-based pricing with cached tokens discounted. | GPT-Researcher `utils/costs.py` | re | `llm_calls.$` | S | P0 |
| RC43 | **Budget model.** A global monthly ledger plus per-source caps. When a cap is hit, the action is `skip_llm` (degrade), not stop, and the switch is logged. | changedetection.io `LLMSettings` | re | A13 | S | P0 |
| RC44 | **MCP-out hardening.** A standard response envelope. Deny-prefix middleware. A host/origin guard. `cap_rows` limits the size of each response. Every tool declares whether it reads or writes. Optionally, lazy tool discovery as OpenBB does. | Vibe-Trading `mcp_server`; TrendRadar MCP; OpenBB MCP extension | re | F1 frontier MCP server | S | P1 |
| RC45 | **OpenBB MCP as an isolated sidecar**, for chat and deep dive only. Not a backend dependency: the default install no longer includes yfinance or FMP, and the dependency tree is heavy. Prices come from yfinance/Stooq behind our own price model; fundamentals come from edgartools. | OpenBB | sidecar (optional) | chat, deep dive | S | P2 |

### From Trading-R1 (paper and terminal; Apache-2.0)
Notes are in [deep/Trading-R1.md](agent_prior_art/deep/Trading-R1.md).

Trading-R1 is a recipe for training a model, not something we can install:
- **What it is:** Qwen3-4B trained with SFT and then RL on about 100k samples (14 tickers, Jan 2024–May 2025). The model writes a structured thesis with quotes, then a 5-class decision.
- **Why its evaluation is weak:**
  - The backtest window (Jun–Aug 2024) falls *inside* the training span and before the base model was released.
  - It is one window of about 63 days on 6 names, with no confidence intervals, no seeds and no transaction costs.
  - It does not compare against the same lab's TradingAgents.
- **Data and reward problems:**
  - The printed label formula `shift(+τ)` computes a *trailing* return, while the text says forward.
  - Quantile cut-offs are taken over the full sample, so they use future data.
  - SEC filings are mapped to every date in their reporting window, so a filing can appear before it was filed.
  - The evidence reward checks only formatting, so a fabricated quote earns full marks.

We take the ideas and fix those gaps:

| # | Component | Source | Mode | Our stage | Effort | Pri |
|---|---|---|---|---|---|---|
| RC46 | **Volatility-adjusted forward outcome label.** `S_h = AR_h / σ20,t`: the abnormal return against the §8.7 benchmark over h ∈ {5d, 20d}, divided by trailing 20-day volatility that uses **only data up to t**. **It is strictly forward (`shift(−h)`)**, with **fixed** buckets (±0.5σ, ±1.5σ) that give a 5-level outcome. It resolves `forecast.direction`, and \|S\| < 0.5 counts as neutral. It replaces RC20's flat ±2% band, which treats a 2% move the same for a mega-cap and a neocloud. | Trading-R1 paper §label construction, fixed | re | §8.10 thesis table, §8.10c / G8 | S | **P0** |
| RC47 | **Asymmetric cost matrix ("PM-cost").** A 5×5 matrix with forecast on the rows and outcome on the columns. A confident call in the wrong direction costs more than a missed move or a hold. It is reported next to Brier, because Brier treats misses symmetrically. We set and publish the matrix values; we do not tune them. | Trading-R1 decision reward | re | §8.10c report | S | P1 |
| RC48 | **Evidence store with IDs the harness assigns and lineage.** Each tool or data call becomes an immutable `EvidenceRecord(id, tool, args, output, inputs, provenance, recorded_at)`. The **dispatcher assigns the IDs, never the model.** `prev:eN.path` passes values between calls without the model re-typing numbers, `lineage()` walks back to the source, and compaction leaves a pointer behind instead of dropping evidence. This extends RC11's `ev-<sha8>` IDs to agent tool calls. | Trading-R1 terminal `runtime/evidence.py` | copy (Apache, keep NOTICE) | deep dive, chat, MCP out | M | P1 |
| RC49 | **Provenance on every tool result, plus grounding rules.** Each result carries `Provenance{source, subject, as_of, method}`. The agent prompts add three rules: a search snippet is not evidence until the page is fetched; reported facts are kept apart from projections ("analysts expect…"); a cause must be dated before the move it explains. | Trading-R1 terminal `contract/spec.py`, `runtime/prompts.py` | copy (Apache) | connectors → `Insight`; agent prompts | S | P1 |
| RC50 | **Deterministic digest lint.** Their structure-reward heuristics become a CI and runtime lint: required sections present (RC30 skeleton), every PM item has a conclusion and a falsifier, at least one evidence ID per bullet, and a quote-to-claim ratio inside bounds. We use it as a gate, not as a reward. | Trading-R1 structure reward | re | digests, G5 regression | S | P1 |
| RC51 | **Source-dropout robustness probe.** Re-run extraction on a gold story with one source removed. The claim should survive, have its confidence lowered, or drop out, but never come back stronger. This is a cheap check that claims depend on the evidence and not on what the model already knows. | Trading-R1 modality dropout | re | §8 eval (optional) | M | P2 |

**Do not adopt from Trading-R1:** reverse reasoning distillation, any fine-tuning, its backtest design, or the paid Tauric data API.

## Decisions this forces
1. **EDGAR:** use edgartools (RC3) instead of our hand-rolled EDGAR connector logic, and keep our connector as a thin wrapper over it, adding cursors, raw capture and budgets. Private labs (Anthropic, OpenAI) appear on EDGAR only as **Form D** until an S-1, so we track Form D and add it to C10.
2. **changedetection.io:** reimplement its diff mechanics on Crawl4AI (RC4) and copy its LLM gate (RC7). Run it as a sidecar only for pages that need scripted browser steps. This supersedes the v0.5 "sidecar option" (A4b).
3. **Agent runtime:** deepagents (RC32) on our LangGraph 1.0, with our own `cache_control` middleware. Its `interrupt_on` is how the register agent's risky writes can pause, if we ever add an approval step.
4. **Citations:** the evidence-ID contract (RC11) plus the number-drift check (RC12) become the backbone of verify for **generated text**: digests, chat and deep dives. The existing verbatim-quote check covers extraction.
5. **No OpenBB dependency** (RC45). No TrendRadar or zotero code (licence). Dexter's ideas are reimplemented, not copied.

## Bugs and anti-patterns to avoid (seen in code)
- **financial-services:** the `orchestrate.py` handoff regex never parses the nested payload, so handoffs silently never fire. The deploy script also drops `output_schema`. *Lesson:* test the guardrail path itself.
- **open_deep_research:** `or True` in an `except` branch ends the research phase on any error. *Lesson:* make failure paths fail loudly.
- **GPT-Researcher:** the reference list is every URL visited, not the URLs actually cited. *Lesson:* derive citations from IDs (RC11).
- **RD-Agent:** the LLM decides whether a new result replaces the best one. *Lesson:* code decides (RC22).
- **zotero-arxiv-daily:** re-embeds the whole seed library on every run. *Lesson:* cache embeddings.
- **Dexter:** the README promises plan/execute/validate phases the code no longer has. FinRobot's README describes a debate that the code never wires up. *Lesson:* README claims are not evidence, so our design doc must describe only what is built.
- **paper-qa:** duplicates the answer when the optional `post` prompt is set.
- **ADK:** its evals only test the canned intro.
