# Frontier Lab Intelligence — feature list (v0.8, 2026-11-14)

**Review update (2026-11-15):** [REVIEW_V5.md](REVIEW_V5.md) records the gaps and changes. The [v5 execution contracts](ARCHITECTURE_V3.md#v5-execution-contracts-2026-11-15) govern recovery, time, budget, publication, config, evidence and evaluation where older text conflicts. Full v3 scope is preserved. Status claims below refer to upstream history unless verified in the target repo.

**v0.8 (decided 2026-11-14): all of architecture v3 is in scope; nothing is removed.** The 17 rows moved to P1 in v0.7 are P0 again. The "first thread" table below is a build order, not a cut.

**v0.7:** applies the principal review.
- New **Initial release** below: the ~20 rows that must work end to end before anything else is built. Re-tiering from v0.7 is **reverted in v0.8**.
- New section **I**: 15 features that were in no earlier doc (noise funnel, card-cohort attrition, silence signals, hiring-intent decoder, analogues, stack profile, price–performance frontier, golden replay, …) and 6 architecture items (stage ledger, insight revisions, frozen register snapshot, compose profiles, canary, reviewer mode).
- **D8** forecast `p`: proposed to run in shadow (recorded, not shown) until n ≥ 30 settled; I5 analogues take its place in the UI.

## First thread (build order for milestone M3; superseded as a scope limit in v0.8)

These rows order the first product path. M3 covers five planes with a decision-log stub; agent execution and measured learning follow in M5/M8. They do not certify all seven planes at M3. Everything else in this file follows in milestones M4–M10.

v0.6 had 61 P0 rows and no `services/frontier/` code. This is the order that gets a real insight on screen soonest. Everything not listed follows in the later milestones.

| Step | Rows | Done when |
|---|---|---|
| 0. Decide | Repo shape (ARCHITECTURE §10), I13 decision ledger | Clean local target repo exists; `DECISIONS.md` has its first entries; remote publication remains a separate step |
| 1. Spine | A12 LLM tracing, A13 budget guard, A14 response cache (with H12–H14), H1 as-of guard, IA1 stage ledger | Every LLM call is cached, metered and attributable to an item and a stage |
| 2. Register | B1 (6 labs first), B2, B3 with anchors only, B8, B10, IA3 frozen snapshot | `register/snapshot.yaml` loads on a fresh clone for $0 |
| 3. Ingest | C1 over RSS, crawl, arXiv, GitHub, HF, EDGAR (no X yet); C2 | 90 days of items and stories in Postgres |
| 4. Read | IA6 pre-triage, C3, C4, C12, C5, H11 | Verified insights with verbatim quotes; quote rate measured |
| 5. Judge | C6, C7, C8, IA2 insight revisions | Tier + why-flagged + suppression reason on every story |
| 6. Deliver | D1, D3, H19, H20; D2 as one weekly digest per audience, cited by evidence ID (H8); E5 archive | Alerts and one digest per lens, all cited |
| 7. Show | E1, E2, E3, E8 (Filtered), I1 noise funnel, E4 read-only | A PM and an engineer can each do their daily loop |
| 8. Trust | A10, A11, IA5 canary, G3, IA4 `core` profile | Clone → running in ≤3 commands on arm64; a dead worker alerts |
| 9. Prove | Gold set, G6 time-to-BIT, I12 golden replay, G4 showcase | Five real insights with what happened next |

**Candidate acceptance cases for the slice:** validate primary-source snapshots, dates and historical eligibility under v5 C3/C9 before these names become real-data tests: the Anthropic S-1, the OpenAI round cut, the IREN–Anthropic contract terms, one open-model release, one talent move.

**Then deepen, in this order:** C10b contract ledger → I2 attrition → I3 silence → I7 frontier + I6 stack profile → I5 analogues → C10 KPIs → C9 trend radar → X connector → E10 chat.

**v0.6:** applies the code-level deep dive of 18 popular repos ([../research/13_repo_components.md](../research/13_repo_components.md); ARCHITECTURE §5b).
- New section **H** lists the reused components. Each carries its catalogue ID (RC#) and how it is adopted:
  - **dep**: added as a dependency
  - **copy**: code copied with attribution
  - **re**: the idea reimplemented
- **A4b** is superseded by H4 (we reimplement the mechanics instead of running a sidecar).
- **D2** now follows the morning-note skeleton (H22).
- **B10** now uses thesis pillars (H23).
- **F1** gains MCP hardening (H30).
- **v0.6.1 (2026-11-13):** Trading-R1 has been deep-dived (RC46–RC51), adding rows H33–H36. G8 now grades PM forecasts with RC46 (outcome scaled by volatility, explained in H33) instead of a flat ±2% band.

**v0.5:** applies the GitHub benchmark of ~120 agentic fund-management projects ([../research/12_github_agent_prior_art.md](../research/12_github_agent_prior_art.md); ARCHITECTURE §5a). New rows are marked **BENCH**:
- A14 response cache and A15 run fingerprint
- C12 isolated untrusted reader, C13 similarity-to-seed baseline, C14 decay watch per type
- D8 calibrated forecast on PM alerts, D9 falsifier field
- G8 Brier calibration report, G9 debate ablation, G10 prior-art section in the design doc
- A4 gains a changedetection.io option

**v0.4:** applies the BIT deep research ([../research/11_bit_capital_deep.md](../research/11_bit_capital_deep.md) §6):
- C10 lab financials and the new C10b compute-contract ledger are now P0;
- B10 thesis registry is now P0, seeded with T1–T16;
- D2 PM digest is a footnoted memo;
- new G6 time-to-BIT benchmark and G7 position-change proxy.

Companion to [ARCHITECTURE.md](ARCHITECTURE.md). This lists what the product does, what is already built on the ather branch `feature/frontier`, and what was missing from v0.2.

**Status values:**
- **built**: on the branch (commit noted)
- **planned**: designed in ARCHITECTURE v0.2, not built yet
- **NEW**: a gap found in this review (v0.3)

**Priority values:**
- **P0**: required for the initial release
- **P1**: makes it clearly useful
- **P2**: stretch

The spec grades three things, in this order:
1. Engineering, "like a production system you would be on call for".
2. Usefulness: "did it surface something we'd want to know, and keep the noise out?"
3. The design document.

The NEW items below mostly close gaps against #1 (operations) and #2 (actionability, why-flagged, trends). v0.2 already covered the pipeline well.

## A. Platform (ather, reusable)
| # | Feature | Status | Pri |
|---|---|---|---|
| A1 | Scheduler v2: cron, catch-up, run-now, pause, per-run cost and trace | built `4e254b7` | P0 |
| A2 | Job runtime: retry, timeout, dead letters, idempotency, system user | built `4e254b7` | P0 |
| A3 | Connector framework: rate limits, cursors, raw capture, budgets, capability profiles | built `4e254b7`, `20f5284` | P0 |
| A4 | Connectors: RSS, crawl, page_diff, arXiv, GitHub (+ identity), HF, X, EDGAR, job boards, GDELT, Semantic Scholar, OpenAlex, Bluesky, YouTube, NewsAPI, Crunchbase, prices (Tiingo/Massive), PDF/CSV | built `20f5284`, `768ad94` | P0 |
| A5 | MCP registry (per-run allow-lists) | built (`connectors/mcp_registry.py`) | P1 |
| A6 | Inbox notifications | built `f8d6358` | P0 |
| A7 | Email and proactive Slack channels | planned | P2 (spec: optional) |
| A8 | Alembic, worker container | built `4e254b7` | P0 |
| A9 | ML experiments on MLflow + price backtests (event-study substrate) | built `7312b84` | P1 |
| A10 | **Ops console**: per-source freshness against expected cadence, pipeline lag, failing jobs, dead letters, LLM spend against budget | NEW | **P0** |
| A11 | **Self-alerting**: watchdog notifications to an `ops` audience (source silent, error rate, budget at 80%, prompt regression) | NEW (P7 partly specified) | **P0** |
| A12 | **LLM tracing**: every LLM call logged with prompt version, model, tokens, $, latency, and the parse/verify outcome (MLflow tracing, already in the stack) | NEW | **P0** |
| A13 | **Budget guard**: hard stop per workflow and per month (€100 total), degrading to the cheaper fallback model before stopping | NEW | P0 |
| A14 | **LLM response cache** keyed on (role, model, prompt version, prompt sha256). Replays, ablations and CI evals re-run for $0 and give identical results (ai-hedge-fund pattern). | BENCH | **P0** |
| A15 | **Run fingerprint**: a sha256 over source snapshots, prompt versions, model IDs, config and register changelog head, printed on every eval report and scorecard number (TraderHarness / FinSight pattern) | BENCH | P1 |
| A4b | ~~changedetection.io as a fallback page-diff source~~ → **superseded by H4/H6** (mechanics reimplemented on Crawl4AI; sidecar only for pages needing scripted browser steps) | BENCH → superseded | — |

## B. Register (spec item 1)
| # | Feature | Status | Pri |
|---|---|---|---|
| B1 | Labs with typed channels, ~40 labs | planned | P0 |
| B2 | People in tiers, with the testable "key" rule (a)–(d) | planned | P0 |
| B3 | Identity resolution (declared links → S2 → Fellegi–Sunter), review queue | planned (GitHub identity connector built) | P0 |
| B4 | Bitemporal membership, claims with provenance, locked claims | planned | P1 |
| B5 | Snowball candidates + weekly `register_promote` | planned | P1 |
| B6 | Register scout agent (proposes, gated) | planned | P2 |
| B7 | Stealth-spinout nodes and talent-move alerts | planned | P1 |
| B8 | Exposure map with typed lab → ticker edges and direction | planned | P0 |
| B9 | Coverage report per lab (blind spots) | planned | P1 |
| B10 | **Thesis registry**: `theses.yaml` seeded with BIT's 16 current lab-linked public theses T1–T16 (research/11 §2), each with the lab signals that support or challenge it. Every PM alert is tagged *supports / challenges* a thesis. | NEW | **P0** |

## C. Ingest → extract → score (spec items 2–5)
| # | Feature | Status | Pri |
|---|---|---|---|
| C1 | 90-day backfill + scheduled ingest | planned (connectors built) | P0 |
| C2 | Dedup → stories (URL, hash, embeddings) | planned | P0 |
| C3 | Triage (cheap, batched) as the main noise gate | planned | P0 |
| C4 | Extraction into `Insight` with verbatim evidence | planned | P0 |
| C5 | Deterministic verify + cross-family judge on flagged items | planned | P0 |
| C6 | Insight + contributor score: ZEN tier rules (gates, materiality, routing), fixed tie-break, sensitivity check; no trained model | planned | P0 |
| C7 | **Why-flagged record**: stored per insight. It holds feature contributions, the rule that fired, the exposure path (lab → mechanism → ticker ±) and the evidence quotes, rendered as-is in the UI. | NEW (spec item 7 asks for it explicitly) | **P0** |
| C8 | **Suppression log**: every story dropped at triage, verify or alert-cap keeps its reason. A "what we filtered" view shows the noise gate working and lets a reader rescue false negatives. | NEW | **P0** |
| C9 | **Trend and theme radar**: weekly counts per (theme × lab) with a novelty-weighted z-score. It emits *trend insights* such as "3 labs published KV-cache compression work in 4 weeks → HBM/flash thesis". | NEW (spec: "recency and trend matter") | P1 |
| C10 | **Lab financials tracker**: time series per lab for revenue run-rate, QoQ growth, funding rounds (size and valuation, including cuts), cash, and S-1 / 10-Q changes; plus headcount (job-board snapshots), API price per Mtok and release cadence. Each point carries a source and is marked *reported* (filing, lab) or *estimate* (press). | NEW (BIT's "KPI-Forecasts" pattern; these facts drove BIT's 6 Nov 2026 "Frontier Labs" update, see research/11 §1) | **P0** |
| C10b | **Lab compute-contract ledger**: counterparty, MW/GW, $/MW, duration, prepaid %, site and power status, start date, mapped to holdings (IREN↔Anthropic/MSFT, AMZN↔Anthropic, ORCL↔OpenAI, Nscale↔MSFT). Alerts on new, changed, delayed or cancelled contracts. | NEW (IREN is ~9% of the flagship; BIT defends it with these contract terms) | **P0** |
| C11 | Nowcast on top of C10 (e.g. hiring velocity vs reported growth) | NEW | P2 |
| C12 | **Isolated untrusted reader**: triage and extract are tool-less calls with a strict JSON schema (`additionalProperties:false`, capped strings). Agents with tools see only verified insights. This is the prompt-injection defence for crawled and X text, following Anthropic's financial-services earnings-reviewer. | BENCH | **P0** |
| C13 | **Similarity-to-seed baseline**: time-decayed embedding similarity to BIT thesis texts and lab-linked papers (zotero-arxiv-daily recipe). It is the third baseline the C6 score must beat. | BENCH | P1 |
| C14 | **Decay watch per insight type**: rolling 8-week hit rate (follow-ups confirmed, \|AR\|). A decaying type becomes a proposed tier change in the trial ledger; code accepts or rejects it (inalpha / AlphaForge). | BENCH | P2 |

## D. Delivery (spec item 6)
| # | Feature | Status | Pri |
|---|---|---|---|
| D1 | Alert rules per audience, daily cap, coalescing per story | planned | P0 |
| D2 | Weekly digests by agent (PM Monday, AI team Friday). The PM digest is a **footnoted memo** in BIT's house format: every claim has a dated source, with an optional German version. | planned (format NEW) | P0 |
| D3 | **Action block on every alert**. PM: *expectation delta → holding → suggested step (review sizing / add to Devil's Advocate agenda / watch)*. AI team: *adopt / trial / ignore + effort + how to try it*. | NEW (spec: "a reader knows what to do") | **P0** |
| D4 | **Follow-ups (expectation tracking)**: an alert can open a watch item ("confirming event X expected by date"). The pipeline resolves it as confirmed / refuted / expired, and the outcome feeds the eval table (§8.10). | NEW | P1 |
| D5 | Counter-reading for holdings above 5% NAV (BIT's Devil's Advocate habit) | planned (only in eval §8.10) → move into the alert format | P1 |
| D6 | **Feedback loop**: thumbs + reason codes become gold labels; mute rules per lab, type or person; weekly threshold recalibration per audience | NEW (`feedback` table only listed) | P1 |
| D8 | **Calibrated forecast on PM alerts**: `{direction, ticker/basket, horizon 5d/20d, p}` frozen at send time and graded later. This turns every alert into a dated probabilistic claim (Prophet Arena / FutureX pattern). | BENCH | **P0** |
| D9 | **Falsifier field**: one line naming the observable event that would prove the reading wrong. When it can be observed, it opens a D4 follow-up automatically (OpenAlice thesis-issue pattern). | BENCH | P1 |
| D7 | Catalyst calendar: earnings dates of exposed tickers, conferences (NeurIPS Dec 2026), IPO and S-1 milestones, launch dates extracted from text | NEW | P2 |

## E. Product surface (spec item 7)
| # | Feature | Status | Pri |
|---|---|---|---|
| E1 | **Audience switch** (PM / AI team), the same data seen through two lenses, like the Private/Professional toggle on BIT's site | NEW | P0 |
| E2 | **Today**: alerts for the audience, newest first, each with its action block and sources | NEW (one line in v0.2) | P0 |
| E3 | **Insight detail**: claim, why-flagged panel, evidence quotes linked to sources, story timeline, exposure path, feedback buttons | NEW | P0 |
| E4 | **Register**: labs and people, identities with confidence, coverage, review queue | planned | P0 |
| E5 | **Reports**: digest archive, each one citing insight IDs | planned | **P0** |
| E6 | **Lab page**: 12-week timeline, KPI tracker chart (C10), top contributors, related tickers | NEW | P1 |
| E7 | **Run view** for digests and deep dives, modelled on BIT's own "AI Agent" widget: sources (latency), then plan + tool-call trace (ms, rows), then artefacts with key results and a verdict badge | NEW | P1 |
| E8 | **Filtered view** (C8) and **Ops** page (A10) | NEW | P0 |
| E9 | Hybrid search (pgvector + Postgres FTS) over insights and items, shared by the UI and the analyst chat | NEW | P1 |
| E10 | Analyst chat + deep-dive agent | planned | P1 |

## F. Interfaces out (fits BIT's stack: AWS, Databricks, Anthropic Managed Agents, Claude Code)
| # | Feature | Status | Pri |
|---|---|---|---|
| F1 | **Frontier MCP server**: `search_insights`, `get_alerts`, `lab_timeline`, `person`, `exposure`. Aion or Claude Code can query it directly, and the thin tool wrappers already exist for our own agents. | NEW | P1 |
| F2 | Read-only REST API + outbound webhook on alert | NEW (read API planned) | P1 |
| F3 | Nightly Parquet export of insights, alerts and scores (S3/Databricks-ready) | NEW | P2 |

## G. Trust, compliance, release process
| # | Feature | Status | Pri |
|---|---|---|---|
| G1 | **GDPR for tracked individuals**: legitimate-interest note, work-related public data only, retention limit, purge-on-request command, no special-category data | NEW | P1 (doc + one command) |
| G2 | Public sources only, so no MNPI path; source ToS per connector profile; audit log of alerts shown | NEW (ToS partly in profiles) | P1 |
| G3 | **Demo data pack**: `pg_dump` of real data, hydrate script, seeded demo user; README takes you from clone to running in ≤3 commands on arm64 | NEW (blocking decision in §10) | **P0** |
| G4 | **Showcase report**: the 3–5 best real insights, with sources and what happened next (the spec requires this in the doc) | NEW | **P0** |
| G5 | Prompt and eval regression gate in CI (golden set, quote-verification rate) | planned (§8 note) | P1 |
| G6 | **Time-to-BIT benchmark**: our first alert date against BIT's first public reaction for 20 dated lab events (research/bit_deep/A §2.4) | NEW | **P0** (cheap, client-specific headline) |
| G7 | **Position-change proxy**: did our lab signals in a quarter precede BIT's position changes (13F + HANSAINVEST reports) in ~25 AI names? Q3 2026 13F (due 16 Nov) held out. Plus a daily snapshot of the factsheet JSON from now on. | NEW | P1 |
| G8 | **Calibration report**: Brier score + 5-bin reliability diagram + hit rate (bootstrap CI) for D8 forecasts at +5/+20 days, against the p=0.5 and base-rate references (ARCHITECTURE §8.10c) | BENCH | **P0** |
| G9 | **Debate ablation**: alerts with vs without the counter-reading step, comparing precision@10, keep rate and $ per kept alert. No open-source debate system publishes this (§8.10d). | BENCH | P2 |
| G10 | **Prior-art section in the design doc**: half a page from research/12 covering what exists, the evidence on agent P&L, where we converge, where we are ahead, and what we rejected (ARCHITECTURE §5a) | BENCH | **P0** |

## H. Reused components from the repo deep dive (v0.6, REPO)
Catalogue IDs (RC#), file paths and mechanics are in [../research/13_repo_components.md](../research/13_repo_components.md). Licence rules:
- **copy** only from Apache-2.0 or MIT sources, with attribution.
- **re** (reimplement) is mandatory for TrendRadar (GPL), zotero-arxiv-daily (AGPL) and Dexter (no LICENSE file).

| # | Component (RC#, source) | Stage | Mode | Pri |
|---|---|---|---|---|
| H1 | **As-of date guard + coverage-gap record** (RC1, TradingAgents `date_window.py`): clamp dates, drop undated items in replays, "unavailable ≠ absent" | ingest / replay / tools | copy | **P0** |
| H2 | **As-filed EDGAR facts** (RC2, TradingAgents `sec_edgar._as_of`) | ingest | copy | **P0** |
| H3 | **edgartools** dependency incl. **Form D** for private labs; `EDGAR_IDENTITY`; per-process rate-limit split (RC3) | ingest / register / C10 | dep | **P0** |
| H4 | **Page-diff mechanics** (RC4, changedetection.io): checksum short-circuit, ignore/trigger rules, never-seen-before lines, `~` moved/trivial lines | ingest | re | P1 |
| H5 | **Search-provider fallback** with multi-key error counts and hard date filter (RC5, daily_stock_analysis) | deep-dive tool | copy | P1 |
| H6 | **LLM intent gate** `{important, summary}`, fail-open, BM25-trimmed, sha256-cached (RC7, changedetection.io) | triage (page diffs) | copy | **P0** |
| H7 | **BM25 pre-filter** ≥0.5×best (RC8, GPT-Researcher) | triage / context packing | copy | P1 |
| H8 | **Evidence-ID citation contract**: writers cite only `ev-<sha8>` from their pack, code renders footnotes and strips unknown IDs (RC11, FinRobot + paper-qa) | verify (generated text) | copy | **P0** |
| H9 | **Number-drift check**: ≤1% ok, ≤10% review, else redact; bps/%/$bn/GW parser (RC12, FinRobot) | verify (generated text) | copy | **P0** |
| H10 | **Typed verifier** `unsupported / contradicted / stale_or_unreleased`, one revision then drop (RC13, OpenAI) | verify judge | copy | **P0** |
| H11 | **Abstain, don't zero** on LLM/parse failure (RC14, ai-hedge-fund) | extract / score | copy | **P0** |
| H12 | **Truncated-reply handling** (RC15, Vibe-Trading) | LLM gateway | copy | **P0** |
| H13 | **Cost from OpenRouter `usage.cost`** + token fallback (RC42) and **degrade-not-stop budget** (RC43, changedetection.io) | LLM gateway (A13) | re | **P0** |
| H14 | **Date-free prompts** so the A14 cache hits on replays (RC41, ai-hedge-fund) | LLM gateway | copy | **P0** |
| H15 | **Insight schema fields** `one_sentence`, `time_sensitivity`, `data_limitations` (RC16, daily_stock_analysis) | extract | re | P1 |
| H16 | **`computed` / `quoted` badge on every number** (RC17, FinRobot) | UI / digests | re | P1 |
| H17 | **Seed-similarity formula** (log-rank weights, pgvector cache; mean vs max vs top-3) for C13 (RC18, zotero-arxiv-daily) | score baseline | re | P1 |
| H18 | **Trial ledger** with code-decided promotion (bootstrap CI vs champion); trial count reported (RC22, RD-Agent) | score calibration | re | P1 |
| H19 | **Send ledger + story timeline** (UNIQUE story/audience/rule/period; new/rising/fading markers) (RC25, TrendRadar) | route / alert | re | **P0** |
| H20 | **"Nothing material" output**, 24 h dup guard, quiet hours (RC26, Dexter) | alert / digest | re | **P0** |
| H21 | **Shrink-only caps** with a suppression-log row per clamp (RC27, ai-hedge-fund) | alert | copy | P1 |
| H22 | **Morning-note skeleton for the D2 PM digest**: top call → lab changes with "our take" → coming up → ideas + falsifier → coverage gaps (RC30, Anthropic FS) | digest | copy | **P0** |
| H23 | **Thesis pillars + per-pillar impact** (strengthen/weaken/neutral), conviction, scorecard for B10 (RC31, Anthropic FS) | register / route | copy | **P0** |
| H24 | **Settled decision log** → "what we got wrong" digest section, as-of lessons (RC19, TradingAgents) | follow-ups / digest | copy | P1 |
| H25 | **Prefetched data pack**: digest agents never fetch numbers themselves (RC37, Vibe-Trading) | digest | re | P1 |
| H26 | **Hash-chained `frozen_alerts` and `audit_log`** (RC28, ai-hedge-fund) | eval / audit | copy | P1 |
| H27 | **deepagents runtime** for digest, deep-dive and chat, with our own OpenRouter `cache_control` middleware (RC32) | agents | dep | P1 |
| H28 | **Deep-dive = supervisor + parallel researchers** (RC33, open_deep_research; fix swallowed-error bug) + **scored contexts, refuse if empty** (RC34, paper-qa) + **loop control** (RC35, Dexter) | agents | copy/re | P1 |
| H29 | **Rubric judge** (contradiction = 0) (RC38) + **groundedness evaluator** (RC39) + **blind mode** (RC23) + **run card** with training-overlap flag (RC24) + **direction calibration** with n≥30 (RC20), using the RC46 label instead of a ±2% band | eval | re/copy | **P0** |
| H30 | **MCP hardening**: envelope `{ok, data, coverage_gaps, as_of, evidence_ids}`, `cap_rows`, deny-prefix, read-only hints (RC44) | F1 | re | P1 |
| H31 | **Guardrail-bypass tests**: every guardrail (schema, isolation, strip, caps) has a CI test that fails if bypassed. These are lessons from bugs found in the Anthropic FS and open_deep_research code. | CI (G5) | re | **P0** |
| H32 | Apprise for email/Slack (RC29); OpenBB MCP as an optional chat sidecar (RC45); trajectory eval cases (RC40); t-stat reweighting (RC21); 3-layer compaction (RC36) | various | dep/re | P2 |

| H33 | **Volatility-adjusted forward outcome label** `S_h = AR_h/σ20,t`, strictly forward, fixed ±0.5σ/±1.5σ buckets, plus a unit test that it cannot look ahead (RC46, Trading-R1 with its look-ahead bugs fixed) | eval (G8, §8.10) | re | **P0** |
| H34 | **PM-cost matrix** reported next to Brier: confident wrong-direction calls cost most; the matrix is published and not tuned (RC47, Trading-R1) | eval (G8) | re | P1 |
| H35 | **Evidence store + provenance for agents**: harness-assigned IDs, `prev:eN` value passing, lineage, a pointer left on compaction; `Provenance{source, subject, as_of, method}`; grounding rules (RC48–RC49, Trading-R1 terminal) | deep dive / chat / MCP | copy | P1 |
| H36 | **Digest lint** (sections, conclusion + falsifier, ≥1 evidence ID per bullet) as a CI/runtime gate (RC50); **source-dropout probe** (RC51, P2) | digests / eval | re | P1 |

## I. New in v0.7 (principal review)
Status for all: **NEW-v4**.

### Product
| # | Feature | Audience | Pri |
|---|---|---|---|
| I1 | **Noise funnel** on Today: fetched → pre-filtered → triaged → extracted → verified → alerted, per audience and week; every number opens the Filtered view at that stage | both | **P0** |
| I2 | **Card-cohort attrition**: diff contributor lists of consecutive model and system cards per lab; emit `talent_move(kind=silent_departure)` candidates, confirmed when a second signal (new affiliation, bio change) appears | PM | **P0** |
| I3 | **Silence signals**: person or channel quiet for k× its own median gap; job role removed; repo archived; published post edited or deleted. Emits `Insight(type=silence)` at low tier unless it joins another signal | PM | P1 |
| I4 | **Hiring-intent decoder**: each new job posting tagged with capability themes (custom silicon, power, robotics, on-device, sales motion); 30-day theme counts per lab against a 90-day baseline, routed through the exposure map | PM | P1 |
| I5 | **Historical analogues**: the 3 nearest past events from `eval_events`, each with the mapped tickers' 5- and 20-day abnormal return. Shown instead of a probability | PM | P1 |
| I6 | **AI-team stack profile** (`config/stack.yaml`): current models, orchestration, eval, retrieval, cost per Mtok. The AI-lens routing rows read it, so ADOPT / TRIAL is relative to what the team runs | AI team | **P0** |
| I7 | **Price–performance frontier**: `model_benchmarks(model, benchmark, score, usd_in, usd_out, licence, source, available_at)` from cards and OpenRouter; alert when a model enters the frontier or dominates a stack-profile model. PM lens shows the same event as pricing pressure | both | P1 |
| I8 | **Experiment card** on TRIAL verdicts: hypothesis, eval, dataset, expected cost, success threshold; outcome logged back as feedback | AI team | P1 |
| I9 | **Questions to ask**: 1–2 diligence questions per PM alert, tied to the falsifier | PM | P1 |
| I10 | **Catch-up brief**: per-user read cursor; "since you last looked" ranked delta | both | P1 |
| I11 | **Corrections log**: retracted and corrected insights with the reason; linked from every affected digest | both | P1 |
| I12 | **Golden replay**: `make replay DATE=…` re-runs a real day from the LLM cache, offline, and prints the alerts it produces | reviewer, CI | **P0** |
| I13 | **Decision ledger** (`DECISIONS.md`) and how-I-worked log, one dated line per agent / LLM / code choice | design doc | **P0** |
| I14 | **Talent-flow matrix**: lab → lab moves per quarter, net flow, co-author groups leaving together | PM | P2 |
| I15 | **Watchlists**: per-user tickers and theses as a ranking tie-break, never a gate | PM | P2 |

### Architecture
| # | Item | Pri |
|---|---|---|
| IA1 | **Stage ledger**: `item_stages(item_id, stage, version, status, attempts, error, cost_usd, started_at, ended_at)`; each pipeline stage is an idempotent Procrastinate job that claims rows. Re-running a stage after a prompt change is `WHERE version < n`. LangGraph is kept for agents only | **P0** |
| IA2 | **Insight revisions**: `insights.revision`, `supersedes_id`, `change_kind ∈ {new, update, correction, retraction}`; alerts fire on a material change of tier, entity or number, not on a repeat | **P0** |
| IA3 | **Frozen register snapshot**: the agent-owned register is exported to `register/snapshot.yaml` + changelog head at each release; a fresh clone loads it and never re-runs bootstrap | **P0** |
| IA4 | **Compose profiles**: `core` (postgres, api, worker, ui) and `full` (+ redis, mlflow, browser-service); Postgres fallbacks for rate-limit buckets and traces | **P0** |
| IA5 | **Canary + dead-man ping**: one synthetic item a day must reach an ops alert through every stage; an external heartbeat fires when the scheduler tick stops | **P0** |
| IA6 | **Deterministic pre-triage** stage: registered-entity match, source authority, BM25 on theme vocabulary; drops write a suppression row | **P0** |
| IA7 | **Reviewer mode** for the live link: read-only demo user, daily spend cap on chat and deep dive, pipeline served from cache | P1 |

## Cut-line if time runs short
- **v0.8:** nothing is cut from v3. If time runs short, submit at the latest finished milestone instead of dropping rows; the list below is kept for the record.
- **Keep:** all P0 items. Deepen next from the `P1 (was P0)` rows, in the order given under the slice.
- **Cut, in this order:** C11, D7, F3, A7, B6, H32, G9, C14, then E10.
- **Rationale:** the spec says "depth beats coverage", and the reviewers ask first about usefulness and noise. C7/C8/D3 (why-flagged, filtered view, action block) are cheap and carry most of that answer.
