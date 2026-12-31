# Frontier Lab Intelligence on ather: architecture (draft v0.6, 2026-11-12)

**Review update (2026-11-15):** [REVIEW_V5.md](REVIEW_V5.md) records the gaps and changes. The [v5 execution contracts](ARCHITECTURE_V3.md#v5-execution-contracts-2026-11-15) govern recovery, time, budget, publication, config, evidence and evaluation where older text conflicts. Full v3 scope is preserved. Status claims below refer to upstream history unless verified in the target repo.

**Versions:**
- v0.2 applied [../research/05_review.md](../research/05_review.md).
- v0.3 adds what v0.2 was missing against the spec's grading order:
  - §4.6 product surface
  - §4.7 why-flagged and suppression
  - §4.8 trends and the lab KPI tracker
  - §4.9 actions and follow-ups
  - §4.10 interfaces out
  - §8a operations
  - §8b compliance
  - build status in §3 and §9
- v0.4 applies the BIT deep research ([../research/11_bit_capital_deep.md](../research/11_bit_capital_deep.md) §6):
  - §4.8: lab financials and the compute-contract ledger become P0.
  - §4.9: `theses.yaml` seeded with T1–T16.
  - §4.5: the PM digest is a footnoted memo.
  - §8: a time-to-BIT benchmark and a position-change proxy.
- v0.5 applies the GitHub benchmark of ~120 agentic fund-management projects ([../research/12_github_agent_prior_art.md](../research/12_github_agent_prior_art.md)):
  - new §5a: what open source does and where we sit
  - §4.3: isolated untrusted reader
  - §4.4: similarity-to-seed baseline and decay watch per type
  - §4.9: probabilistic forecast and falsifier on PM alerts
  - §8: calibration (Brier) and debate ablation
  - §8a: LLM response cache and run fingerprint
  - §4.2: changedetection.io option
- v0.6 applies a **code-level deep dive of 18 popular repos** ([../research/13_repo_components.md](../research/13_repo_components.md), components RC1–RC45):
  - new §5b: component adoption map
  - §4.2: edgartools and Form D; diff mechanics from changedetection.io
  - §4.3: evidence-ID citations, number-drift check, typed verifier
  - §4.4: seed-baseline formula and trial ledger
  - §4.5: morning-note digest, a "nothing material" output, and a send ledger
  - §4.9: thesis-tracker format and settled decision log
  - §4.10: MCP hardening
  - §8 and §8a: rubric and groundedness judges, truncation, cost and budget handling
- The feature list with status and priorities is in [FEATURES.md](FEATURES.md).

Inputs:
- Research on the client, the references and the competitors: [../research/](../research/00_summary.md)
- Notes on the platform we build on: [../research/04_platform_review.md](../research/04_platform_review.md)

## 1. The idea in 30 seconds
We build on **ather**, our agent harness, in two layers.

1. **Platform upgrades to ather**, reusable for explai and any future project:
   - durable cron schedules (similar to Claude Code Routines and Codex Automations)
   - a source-connector framework
   - an MCP server registry
   - a crawler alongside the existing browser-use service
   - proactive notifications
   - migrations
   - a separate worker process
2. **A `frontier` domain package**, following ather's `services/rfq` template. Its pipeline runs:

   register → ingest → dedupe/cluster → triage → extract → verify → score → route → alert/digest

   The two audiences are BIT's PMs and the AI team.

**Rule carried over from asendia_jam:** the pipeline fetches and does the arithmetic; the LLM reads and writes. Agents are used only where judgement or open-ended tool use helps: digests, deep dives, and chat over the insight base.

## 2. System view

> The combined diagram (this view merged with the ather v2 harness planes) is in [ARCHITECTURE_V3.md](ARCHITECTURE_V3.md).

```mermaid
flowchart LR
  subgraph Sched["ather Scheduler v2 - Procrastinate on Postgres"]
    S1["cron schedules<br/>pipeline or agent target"]
  end
  subgraph Conn["Connector runtime"]
    C1["RSS / lab blogs"]
    C2["Crawl4AI<br/>Anthropic, Meta, xAI pages"]
    C3["arXiv API/RSS"]
    C4["GitHub REST + ETag"]
    C5["HF Hub + Daily Papers"]
    C6["X API since_id<br/>about 20 accounts, no backfill"]
    C7["SEC EDGAR<br/>lab S-1s, partner 8-K/10-Q"]
    C9["Job boards, pricing pages,<br/>changelogs, OpenRouter models"]
    C10["GDELT / news RSS<br/>corroboration + lead time"]
    C8["S2 / OpenAlex enrichment"]
  end
  RAW[("raw_items<br/>payload + hash")]
  S1 --> C1
  S1 --> C2
  S1 --> C3
  S1 --> C4
  S1 --> C5
  S1 --> C6
  S1 --> C7
  S1 --> C9
  S1 --> C10
  C1 --> RAW
  C2 --> RAW
  C3 --> RAW
  C4 --> RAW
  C5 --> RAW
  C6 --> RAW
  C7 --> RAW
  C9 --> RAW
  C10 --> RAW
  S1 --> C8
  C8 --> RAW
  REG[("register<br/>labs, people, identities,<br/>exposure map")] -->|"sources, handles"| S1
  RAW --> DD["dedupe + cluster<br/>hash, URL, embeddings to stories"]
  DD --> TR["triage<br/>cheap LLM, batch"]
  TR -->|relevant| EX["extract<br/>structured Insight + quotes"]
  EX --> VF["verify<br/>quote match, entity, date;<br/>judge on flags only"]
  VF --> SC["score<br/>insight + contributor"]
  SC --> RT["route<br/>exposure map to audiences"]
  RT --> AL["alert rules"]
  RT --> DG["digest agents<br/>PM / AI team"]
  AL --> NT["ather Notify<br/>inbox, email, Slack"]
  DG --> NT
  SC --> DB[("insights, scores,<br/>evidence, why_flagged")]
  TR -.->|"dropped + reason"| SUP[("suppression_log")]
  VF -.->|"dropped + reason"| SUP
  AL -.->|"dropped + reason"| SUP
  DB --> TRD["trend radar +<br/>lab KPI tracker"]
  TRD --> RT
  AL --> FU[("follow-ups<br/>confirm / refute / expire")]
  DB --> UI["web UI<br/>Today, insight + why-flagged,<br/>lab page, register, reports,<br/>filtered, ops"]
  SUP --> UI
  DB --> CH["analyst agent chat<br/>+ MCP: GitHub, HF, X, Playwright<br/>+ browser-service"]
  DB --> OUT["frontier MCP server<br/>REST + webhook, Parquet export"]
  FB["feedback<br/>thumbs, mute, reason"] --> DB
  OPS["ops: freshness, lag, errors,<br/>LLM traces, budget"] -.->|"self-alerts"| NT
```

**Processes** (docker-compose, all from the same image):
- `api`: FastAPI and SSE, the existing ather app.
- `worker`: **new**. Runs the Procrastinate worker for schedules, connectors and the pipeline, so ingestion never competes with chat.
- `postgres` (pgvector), `redis` (rate-limit buckets and SSE), `browser-service` (existing), `ui`.

## 3. Platform upgrades to ather (generic, not BIT-specific)

| # | Upgrade | Design | Replaces / extends |
|---|---|---|---|
| P1 | **Scheduler v2** | `schedules` table holds `cron`, `tz`, `target_kind` (`pipeline` \| `agent`), `target` (a Python entrypoint or an `agent_id` plus prompt template), `tool_allowlist`, `mcp_allowlist`, `catchup` (skip, once or all), `max_concurrency`, `timeout_s`, `retry` (max and backoff), `context_mode` (fresh or continue), `notify`. Procrastinate periodic tick → croniter computes due and missed fire times → enqueue with `queueing_lock=schedule_id`. `schedule_runs` records status, trace, tokens, cost, artifacts and error. Supports run-now, pause and resume. | Replaces the HOURLY/DAILY enum in `automations` and the non-retrying `agent_jobs` loop. The existing automations become `target_kind=agent` |
| P2 | **Job runtime** | Every job gets retry with exponential backoff, a timeout, a dead-letter state, idempotency keys and a system user for background runs (no credit checks, no stray conversations) | `services/agent_jobs.py` |
| P3 | **Connector framework** | `SourceConnector` protocol with `capabilities()`, `list_changes(since, cursor)`, `fetch(ids)`, `normalize(raw) -> Item`, `classify_error()`. The shared runtime owns Redis token-bucket rate limits per source, raw capture, watermarks that advance only after commit, ETag/`since_id` cursors, and the dead-letter queue. A YAML capability profile per source records limits tagged C/O/U/A. | New `services/connectors/` |
| P4 | **MCP registry** | `mcp_servers` table holds URL, transport, auth reference, a readonly flag and a toolset list. Tools are loaded per agent run from the agent's or schedule's allow-list through the existing `MultiServerMCPClient`. Seeded with GitHub (official, `/readonly`), Hugging Face (official) and Playwright MCP. XMCP is registered but off by default because it costs money. | Generalises the env-only GitHub/ClickUp wiring in `agents/tools.py` |
| P5 | **Crawl + browser** | A `crawl` connector (Crawl4AI: index-page diff, then new pages to markdown, falling back to trafilatura). browser-service (browser-use) is kept for agentic, opt-in, low-volume browsing. | New connector, plus the existing browser-service |
| P6 | **Notify** | `notifications` table with audience, severity, payload and channel status. Channels: in-app inbox (reuses `automation_inbox_items`), SMTP email (reuses `email_service`), and a proactive Slack `chat.postMessage` to a configured channel. | Channel delivery today is reply-only |
| P7 | **Hygiene** | Alembic migrations (initial revision from `Base.metadata`); move RFQ/CAD dependencies into an optional extra so the image is no longer pinned to amd64; health endpoints per schedule and connector; a watchdog alert when a source goes quiet or a run fails N times. | `create_all` bootstrap |
| P8 | **ML experiments + prices** | MLflow-tracked finance models and backtests; price providers (Tiingo free tier, Massive). This is the substrate for the §8.7 event study. | New `services/ml/` |
| P9 | **Ops + LLM tracing + budget guard** (NEW, §8a) | Ops page, self-alerts to an `ops` audience, a traced LLM gateway, and hard € caps per workflow and per month | Extends P7 |

**Build status on `feature/frontier` (2026-11-12):**
- **Built:** P1, P2, P3 (with about 20 sources: RSS, crawl, page_diff, arXiv, GitHub + identity, HF, X, EDGAR, job boards, GDELT, S2, OpenAlex, Bluesky, YouTube, NewsAPI, Crunchbase, prices, PDF/CSV), the P4 registry, P6 inbox, P7 Alembic + worker, and P8.
- **Not built:** P6 email/Slack, and P9.
- **Domain:** no `services/frontier/` package exists yet, so everything in §4 is still to build.

## 4. Frontier domain package

Layout, copied from `services/rfq`:
```
backend/services/frontier/
  register.py   resolve.py   ingest.py   cluster.py   triage.py
  extract.py    verify.py    score.py    route.py     alerts.py   digest.py
  explain.py    (why_flagged + suppression_log)   trends.py   kpis.py   followups.py
  feedback.py   mcp_server.py (frontier MCP, §4.10)
  prompts/      (full prompts, versioned)
  config/       labs.yaml people.yaml exposure_map.yaml theses.yaml sources/*.yaml rules/{gates,materiality,routing}.json
  tests/        (fixtures; runs offline)
backend/cruds/frontier.py        (tables)
backend/endpoints/frontier.py    (read API)
backend/tools/frontier_tools.py  (thin @tool wrappers for agents)
backend/seed_data/agents/frontier_*.md
```

### 4.1 Register (the foundation)
- **Labs:**
  - Frontier: OpenAI, Anthropic, Google DeepMind, Meta (FAIR/MSL), xAI, Mistral.
  - **Labs of held hyperscalers and suppliers:** Amazon AGI (Nova, Trainium), Microsoft AI (MAI), NVIDIA research (Nemotron).
  - **Chinese open-model labs:** DeepSeek, Qwen (Alibaba), Moonshot, Zhipu, MiniMax. They matter for the AI team's "cheaper open model" question and as an export-control/semis signal.
  - **Other Chinese labs:** Tencent Hunyuan, Baidu ERNIE, ByteDance Seed.
  - **European labs:** Mistral, Black Forest Labs, Hugging Face, Aleph Alpha, Poolside, H Company. Google DeepMind's London base is covered under GOOGL.
  - **Other regions:** Sakana (JP), Naver HyperCLOVA (KR), LG AI Research Exaone (KR), TII Falcon (UAE).
  - **Spinouts:** SSI, Thinking Machines, Reflection, Periodic Labs, AMI Labs, Core Automation and others.
  
  Each lab has typed **channels**: blog/RSS, model and system-card pages, pricing page, API changelog, job board, X org account, GitHub org, HF org, and SEC filings where they exist (Anthropic, CIK 2130357).
- **People** (target ~150), in three tiers:
  - Leaders: founders, chief scientists, heads of research.
  - **Layer below:** core contributors on the lab's last two system/model cards, first and last authors on its last 12 months of arXiv papers, and top committers to lab GitHub orgs. These are ranked by recent output, which makes "key" a data-driven choice, not only the famous names. arXiv and GitHub are thin for OpenAI and Anthropic, so the system cards and engineering blogs carry those two labs. The doc states this bias.
  - Watched alumni: people who left a lab in the last 12 months.
  - **Rule, testable:** "key" = (a) or (b) or (c) or (d), where (a) is founders and research leads, (b) is card contributors, (c) is top-decile recent output within the lab, and (d) is alumni from the last 12 months. We report coverage: the share of window events that involve a registered person.
  - **Rule details:**
    - (b) ranks "core/lead" sections above flat alphabetical contributor lists. Epoch's notable-models list seeds which cards count.
    - (c) uses fractional credit (1/n authors) over the last 3 years, not h-index, because h-index varies 2–3× by database (Leiden Manifesto).
    - Evidence for (b) is anecdotal but strong: all 8 Transformer authors left Google, and 13 of 29 AlphaFold2 authors have left DeepMind.
  - **Known biases** (stated in the design doc):
    - 99.8% of Semantic Scholar authors have no affiliation, so employers come from cards, lab blogs, GitHub `company` and bios. S2 and OpenAlex supply output counts only.
    - Romanized Chinese names and common surnames always need a strong anchor or a cross-family second opinion before a merge.
- **Identities:** `identities(person_id, platform, handle, confidence, evidence)`. Resolution order:
  1. Links people declare themselves: personal site, GitHub `twitter_username` and `blog`, S2/ORCID pages.
  2. Semantic Scholar `authorId`.
  3. Fuzzy match on name plus affiliation plus co-authors, scored with Fellegi-Sunter weights.
  
  A match below the confidence threshold goes to the register agent's `judge`/`merge` tools. A merge needs a strong anchor or a second model from another family to agree, and every merge is logged and can be reverted.
- **Affiliation history** (`affiliations` with time ranges) makes talent moves detectable as events, for example a new affiliation on arXiv, a changed X bio, or a new GitHub org.
- **Exposure map** (`exposure_map.yaml`), curated by us. It runs **theme → mechanism → tickers → direction (+/−) → BIT holding flag**, for example "long-context / KV cache → HBM demand → MU, 000660.KS, 005930.KS, + (held)". This mapping is where the domain judgement lives. It is **two-sided**:
  - *Beneficiaries:* neocloud (IREN, CRWV, NBIS, ORCL), memory, optical (LITE, ANET), foundry, custom silicon (AVGO, MRVL), hyperscaler partners, power (VRT, CEG, BE) and AI security.
  - *Negatives:* an efficiency breakthrough is − for GPU and capex names. Custom silicon is − for NVDA. Lab financing stress is − for compute providers with concentrated counterparties. **A lab launching vertical agents is a moat threat** to application holdings (Hinge Health, Navan) and to horizontal SaaS.
- **Lab → listed-ticker map** (part of `exposure_map.yaml`). We **track every lab, but grade alerts only on listed stocks**:
  - for a listed lab, its own stock;
  - for a private lab, the listed investors, suppliers, partners and competitors it affects.
  
  The parent's own stock is a weak test for a lab inside a mega-cap. AI news barely moves GOOGL, so partner and supplier tickers carry most of the evidence. Private-lab facts (S-1 numbers, funding rounds, Form D) are stored as supporting evidence, not as the score.

  | Region | Lab | Status | Tickers graded |
  |---|---|---|---|
  | US | Google DeepMind | listed | GOOGL; AVGO (TPU) |
  | US | Meta AI | listed | META; NVDA, AVGO, MU (capex) |
  | US | Microsoft AI, Amazon AGI, NVIDIA | listed | MSFT; AMZN, MRVL (Trainium); NVDA |
  | US | OpenAI | private | MSFT, ORCL, AMD, AVGO, NVDA, MU, 000660.KS, 9984.T (SoftBank) |
  | US | Anthropic | private (S-1 filed) | AMZN, GOOGL, IREN, NVDA; app/SaaS names for moat threats |
  | US | xAI | private | NVDA, DELL, SMCI |
  | China | Qwen (Alibaba) | listed | BABA / 9988.HK |
  | China | Hunyuan (Tencent), ERNIE (Baidu) | listed | 0700.HK, BIDU / 9888.HK |
  | China | Zhipu, MiniMax | HK-listed early 2026 (verify tickers) | own HK tickers |
  | China | DeepSeek, Moonshot, ByteDance Seed | private | NVDA, AVGO, TSM (efficiency or export shock, often −); BABA and 0700.HK (Moonshot investors); 0981.HK (SMIC), 688256.SS (Cambricon) |
  | Europe | Mistral | private | ASML (lead investor), NVDA; SAP (EU sovereign-AI demand) |
  | Europe | Aleph Alpha, Black Forest Labs, Hugging Face, Poolside, H | private | mostly AI-team signals; graded on the adoption metrics in §8 item 7, not on prices |
  | Asia other | Naver, LG Exaone, Sakana | listed / listed / private | 035420.KS, 003550.KS; Sakana graded on adoption |

  **Benchmarks by market:**
  - US: QQQ for software and platforms, SOXX for semiconductors and hardware.
  - China/HK: Hang Seng Tech (3033.HK) or KWEB.
  - Europe: STOXX Europe 600 Technology (EXV3.DE).
  - Korea/Japan: EWY/EWJ.

  **Day 0** is the first trading session on that exchange after the item's `available_at` in UTC. A late-evening US lab post is day 0 for Hong Kong the next morning.
- **Lifecycle (snowball loop).** Labs and people carry `status ∈ {core, watch, candidate, retired}`.
  - **Candidates come from ingestion:** co-authors of registered people, `scholar.author_search` hits, new GitHub orgs or affiliations seen on registered people, and unregistered names the extractor attributes claims to.
  - **The register agent decides promotion** (see below). The key rule (a)–(d) is computed as features for it. An entity with no item for 6 months is a retirement suggestion; the agent retires it or gives a reason to keep it.
  - Consequence: the layer below keeps up with talent moves with no hand-edited YAML and no approval queue.
- **Versioning, bitemporal (needed for the as-of eval in §8).** Each row of `register_membership`, `affiliations` and `identities` carries two time ranges: `valid_from`/`valid_to` (when it was true) and `recorded_at`/`superseded_at` (when we knew it). Tables are append-only: a correction adds a new row and closes the old one. `register_as_of(d)` returns rows that were valid on d **and** recorded on or before d. A move learned in week 10 and backdated to week 2 therefore does not appear in a week-2 replay. The YAML seed lives in git. Prior art: CRSP and FIGI IDs never reused; Fowler/XTDB bitemporal history (`research/09_register_prior_art.md` §2.3).
- **Claims with provenance.** The fields that change (employer, role, handles, bio) live in `claims(entity_id, prop, value, source_id, retrieved_at, first_seen, last_seen, confidence, status)`. They are not columns on the person or lab rows.
  - **Current view:** a SQL view picks one value per field by a survivorship rule. Employer comes from the most reliable source, then the most recent. Handles come from the newest verified observation.
  - **Edit protection:** a claim a human has corrected is locked. The extractor and the register agent can only add a competing claim, which is noted in the changelog (as in OpenCTI's max-confidence rule).
  - **Rejected alternative:** a full OpenSanctions-style statement store for every field. It is overkill for about 150 people and 40 labs.
- **Two quality scores.**
  - **Source `reliability` (Admiralty A–F, G for impersonation), on channels and sources:** lab domain or verified org handle = A, staff = B, third party = C–D.
  - **`confidence` 0–100, on each claim.**
  
  The existing `authority` field becomes A, B or C on this scale.
- **Resolution judgements.** `resolution_judgements(a, b, verdict ∈ same/not_same/unsure, by, at, evidence)`.
  - **Transitivity:** verdicts are applied transitively, and the system never asks about the same pair twice.
  - **Proposals:** Splink (Fellegi–Sunter) proposes pairs, shows the evidence behind each score, and uses the judgements as training labels.
  - **Merges and splits:** a merge turns the old ID into a redirect. Splits are always manual.
  - **Platform IDs:** the X and GitHub numeric user IDs are stored next to the handle, so a rename does not break identity. A weekly job rechecks external IDs (S2, OpenAlex), because those get remapped.
- **Stealth spinouts and talent-move alerts.**
  - **Signal types:** employment (left the lab, no new employer), network (bio says "stealth" or "building", ex-colleagues regroup), footprint (new domain, Form D, new GitHub org).
  - **Stealth node:** two or more registered people showing departure signals of *different* types create a `stealth` lab node with `status=candidate`. It merges into the named company when that company appears, with a "previously known as" link.
  - **Alerts:** an alert needs an employment signal plus a network or footprint signal. One signal type alone only creates a candidate event, because single signals give too many false positives (Harmonic).
- **Exposure edges are typed, not just themes.** Two kinds of lab → ticker edge:
  - `parent` (consolidated, e.g. DeepMind → GOOGL);
  - `economic` (investor, compute supplier, cloud partner, competitor), with a weight where one is disclosed and a `disclosed | estimated` flag with its source (e.g. the Anthropic S-1).
  
  Themes still route insights; edges decide which tickers are graded.
- **Register agent (`frontier_register_agent`): owns the register.** *Decision (2026-11-12): no human configures what is tracked.* The agent decides which labs, people, channels and identities to track, and with what status. Deterministic code plays three roles:
  1. **The agent's hands:** connectors fetch at volume once the agent has added a channel.
  2. **The agent's senses:** discovery diffs (§4.1b) land in its inbox.
  3. **Its guardrails:** every write tool checks evidence before committing.

  Humans are optional auditors, not gatekeepers.

  **Inputs, not config.** The agent starts from a *problem brief* (`industries/<name>.md`): the industry, the audiences and the decisions they make, the exposure map, and the BIT holdings. It does not start from a list of entities.
  - **Bootstrap:** an empty register plus the brief. The agent builds the first register itself: labs, channels, leaders, then the layer below.
  - The lab list and the tiers above are the **expected output of that bootstrap**. They are used as an eval checklist (recall of known labs), not as a seed.

  **When it runs** (P1 `target_kind=agent`, all budgeted):

  | Run | Trigger | Job |
  |---|---|---|
  | Bootstrap | Once per industry | Build the register from the brief |
  | Daily cycle | Cron | Work the inbox: discovery candidates (§4.1b), talent signals, unregistered names from extraction, quiet or broken channels. Decide, act, write a rationale. |
  | Event | Outbox (§4.1a) | Urgent cases only: two or more talent-signal types on a core person, a new card PDF, a channel returning 404 |
  | Weekly review | Cron | Re-rank people within each lab, retire stale entities, check coverage gaps, and write the **register changelog** |

  **Write tools: the agent acts through them, and each one checks its input.** A rejected call returns the reason to the agent, so it can fix its input or drop the change.

  | Tool | What it does | Check inside the tool (code) |
  |---|---|---|
  | `add_entity(kind, name, evidence, rationale)` | New lab, person or stealth node, status `watch` | Each quote appears verbatim at its URL; dedupe against the register, with Splink above a threshold returning "possible duplicate of X" |
  | `add_channel(entity, type, url, cadence)` | Configures a connector; the reconciler starts fetching | URL fetches, robots.txt allows it, the type matches the URL pattern or content sniff, the cadence is within the per-type bounds |
  | `link_identity(person, platform, handle, evidence)` | Adds a handle with its numeric ID | Handle exists on the platform's API; there is evidence |
  | `record_affiliation(person, org, role, valid_from, evidence)` | Writes a claim | Evidence verified; the date is not in the future |
  | `set_status(entity, status, rationale)` | `watch` / `core` / `retired` | `core` is capped at N per lab and 150 in total, which forces the agent to rank |
  | `merge(a, b, evidence)` / `judge(a, b, verdict)` | Identity resolution | A merge needs either a strong anchor (shared ORCID, a numeric ID, a declared link) or a judge from another model family agreeing |

  Read tools: crawl, browser-service, GitHub/HF MCP, `scholar`, search, `register_query`, `coverage_report`, and the key-rule features (output rank, card contributor, alumni). The key rule (a)–(d) becomes **features the agent sees**, not a gate. The agent can promote someone outside the rule, but it must give a rationale, and these exceptions are counted in eval.

  **Risk tiers: what needs a second opinion.**
  - **Applies immediately:** add `watch` entities, channels, identities with strong anchors, affiliations, and retirements.
  - **Needs a second model from another family to agree** (one cheap call): promotion to `core`, person merges, and a stealth node that can trigger a PM alert.
  - **Never allowed:** deleting history, or overwriting a claim a human has corrected. A human correction locks the claim, so humans can still steer without configuring anything.

  **Why this stays reproducible.** Every agent action is a row in an append-only `register_changelog`: action, arguments, evidence, rationale, model, prompt version and the two timestamps (bitemporal, §4.1). Backtests **replay the changelog with `register_as_of`; they never re-run the agent**, so the agent's nondeterminism never reaches the eval. This answers the concern that "an agent-owned register is not replayable".

  **Human surface (optional).**
  - The weekly register changelog appears in the app: what was added or retired, and why, with sources.
  - Every change has a one-click revert, which also locks that claim.
  - No YAML edits and no approval queue.

  **Guardrails.**
  - Daily token and tool-call budget, with at most 100 writes a day.
  - Core caps per lab and in total.
  - **Circuit breaker:** if the write-check rejection rate goes above 30% in a run, or more than 20% of core changes in a week, the agent is paused and ops is alerted (§8a).

  **Cost and model.**
  - Sonnet 5.5 is the default (multi-hop browsing). The second-opinion judge is from another family.
  - Bootstrap: about $5–15 once. Daily cycle: about $1–3 uncapped, so **capped at $1/day for the pilot** (§6).
  - **Budget check:** with the X API at about $15–30, the total is about €70–95 against the €100 budget. The cap is what keeps us inside it. In production, about $40–90 a month.

  **Eval** (§8). Because there is no approval queue, quality is measured after the fact:
  1. **Weekly audit sample:** 20 random agent writes, labelled once by a human or the cross-family jury, giving precision per tool.
  2. **Recall:** bootstrap output against the checklist of known labs and leaders in this section.
  3. **Coverage** (§4.1): the share of window events that involve a registered entity.
  4. **Discovery lead time** (§4.1b).
  5. **Usefulness:** the share of alerted insights that involve agent-added entities.
  6. **Churn:** how often an entity flips status. High churn means unstable judgement.

  *Rejected:*
  - **Agent proposes, human approves.** A weekly approval queue is exactly the human configuration the user wants gone, and it becomes the bottleneck.
  - **The agent fetching everything itself instead of configuring connectors.** That is about 100× the cost for the same diffs, and nothing could be replayed.
  - **Pure rules with no agent.** Rules can't read team pages, judge a new lab's relevance, or weigh exceptions to the key rule.

### 4.1a Keeping the register fresh: triggers, lanes, reconciler

**Crawling lab websites is a scheduled crawler job, not an agent.** Fetching has three tiers:

| Tier | What | Handles |
|---|---|---|
| 1. Feed/API fetch | `rss`, `github`, `arxiv`, `edgar`… | Anything with a structured endpoint |
| 2. **Crawler jobs** (P5, scheduled, deterministic) | `crawl`: diff of configured index pages, then new pages to markdown, PDFs included. `page_diff`: changes on fixed pages (team, pricing, changelog). Crawl4AI renders JavaScript. | Lab sites without feeds; **this is the crawler** |
| 3. Register agent | `frontier_register_agent` with browser-service | Decides what to track and configures tiers 1–2; browses only where judgement is needed |

**Gap in the crawler: site discovery (`site_map` stream, to add).** Today `crawl` and `page_diff` only visit URLs that have been configured. A new `/research/` section, a new careers host or a new system-card path stays invisible until something adds it. Code has no robots.txt or sitemap handling yet. The new stream works per lab domain, weekly:
1. Fetch `robots.txt` and obey it (disallow rules and crawl-delay). A shared robots cache in `connectors/http.py` applies to every crawler, so all of them become compliant.
2. Read the URLs in `sitemap.xml` and any nested sitemaps. With no sitemap, fall back to a bounded same-host crawl: depth 2, at most 300 pages, HTML only.
3. Snapshot the URL inventory and diff it against last week's copy.
4. Classify **new path prefixes** with rules: `/news|/blog|/research` → index channel, `/careers|/jobs` or Greenhouse/Ashby hosts → job board, `/team|/about|/people` → leader page, `*.pdf` under card-like paths → card. Each match lands in the register agent's inbox as a channel candidate, with the URL as evidence.
5. New prefixes the rules can't classify also go to the inbox, flagged "unclassified". The agent inspects them and decides.

The register agent decides which proposals to accept, through `add_channel`. The reconciler then starts the `crawl`/`page_diff` schedule.

*Rejected:* a full-site recursive crawl on every run. Most pages never change, it is impolite to the lab, and a sitemap diff finds new sections for a few requests a week.

**The agent decides; connectors do the repetitive fetching.** Known entities are refreshed by the same deterministic connectors that ingest content. They run in *snapshot* mode: `Snapshot` + `ChangeBatch` in `connectors/base.py` already diff each profile against the last copy.
- Pages that need JavaScript are rendered by Crawl4AI's headless browser. That is a browser, but driven by code, not an agent.
- The register agent reads the *diffs* (new affiliation, quiet channel, new sitemap section) and decides what they mean. It does not re-fetch the same profiles itself.
- *Rejected:* an agent that browses every lab and person on every refresh. That is about 100× the cost for the same diffs, and nothing could be replayed.

```mermaid
flowchart LR
  subgraph Triggers
    CR["cron<br/>P1 scheduler"]
    WH["webhook / WebSub<br/>receiver"]
    ST["stream consumer<br/>Bluesky Jetstream"]
    EV["internal events<br/>outbox table"]
  end
  CR --> Q
  WH --> Q
  ST --> Q
  EV --> Q
  Q[("Procrastinate queue<br/>idempotency key")]
  Q --> CONN["deterministic connectors<br/>snapshot streams"]
  Q --> AG["register agent<br/>daily cycle + events, budgeted"]
  CONN --> RAW[("raw_items / snapshots<br/>immutable")]
  RAW --> OBS["observation diff<br/>to agent inbox"]
  OBS --> AG
  AG -->|"write tools"| GATE["checks inside each tool<br/>evidence, handle, dedupe, caps"]
  GATE --> LOG[("register_changelog<br/>append-only")]
  LOG --> REG[("register<br/>bitemporal")]
  LOG -.->|"weekly changelog, revert"| HU["optional human audit"]
  REG --> REC["reconciler"]
  REC -->|"upsert sources, cursors,<br/>WebSub subs, stream filters"| CR
  REC --> WH
  REC --> ST
```

**Three kinds of trigger, one path.** Every trigger only *enqueues* a job. Every job writes raw data first, then goes through the same normalize → diff path into the agent's inbox. A webhook and a poll of the same change therefore dedupe on `(source, external_id, content_hash)`.

| Trigger | Used for | Rule |
|---|---|---|
| **Schedule** (P1 cron) | Almost everything. Third-party sources rarely push, so polling is the default. | Cadence follows how often the source changes and what it costs (table below). Conditional requests (ETag, `since_id`) make most polls free. |
| **Push** (webhook, WebSub, stream) | Only where it is free and covers sources we don't own:<br>– WebSub hubs on blog feeds that advertise one<br>– YouTube channel WebSub<br>– Bluesky Jetstream filtered to registered DIDs<br>– Hugging Face webhooks on watched orgs `[verify that third-party orgs are allowed]` | Push is a **hint, not the source of truth**: a slower reconciliation poll still runs, because pushes get lost.<br>The receiver checks the HMAC signature (`X-Hub-Signature-256` and similar), dedupes on delivery ID, returns 202 within 1 s and enqueues.<br>WebSub leases are renewed by a daily job. |
| **Internal event** (outbox table, written in the same transaction as the change) | Register work caused by the pipeline:<br>– unregistered name extracted → `candidate` in the agent's inbox<br>– new card PDF ingested → contributor-list extraction<br>– identity snapshot changed → re-resolve, plus a talent-signal check<br>– channel 404, redirect or silent for N× its cadence → the agent rediscovers the channel | Each event type maps to one handler. The register agent's runs share a daily budget, with a 15-tool-call cap per event run. |

*Not push-capable, so polled:*
- **GitHub:** webhooks need admin rights on the repo or org.
- **X:** the filtered stream needs a paid tier above our budget, and the Account Activity API only covers accounts we own.
- **arXiv:** daily announce.
- **SEC EDGAR:** feeds polled within its 10 req/s limit.
- **Greenhouse and Ashby job boards.**

**Refresh cadence for register data** (separate from content ingest in §4.2):

| Register stream | Connector | Cadence | Feeds |
|---|---|---|---|
| GitHub user profiles (company, bio, blog, twitter_username, orgs) | `github.profiles` snapshot | daily | identities, employer claims, talent signals |
| Lab GitHub contributors | `github.contributors` | daily (202 → retry) | key rule (c) |
| X and Bluesky bios of registered people | `x` user lookup (batched, cheap) / Jetstream profile events | daily / push | employer and "stealth" claims |
| Semantic Scholar authors (papers, aliases) | `scholar.authors` | weekly | key rule (c), affiliation hints |
| Lab team, about and research-lead pages | `page_diff` (Crawl4AI for JS pages) | weekly | leader claims |
| Model and system card PDFs | event from content ingest → `pdf` | on arrival | key rule (b) |
| Lab job boards | `job_board` snapshot | daily | hiring shifts, new-team signals |
| SEC Form D and S-1 (stealth and spinout footprint) | `edgar` | daily | stealth nodes, exposure edges |
| External ID recheck (S2, OpenAlex remaps) | `scholar` / `openalex` | weekly | identity redirects |

**The reconciler: the register is declarative, and subscriptions are derived from it.** The register says *what* to follow. A reconcile job derives *how* and runs on every changelog write and nightly. It upserts `sources` and `source_cursors` for the cron lane, (un)subscribes WebSub topics, and rebuilds the Jetstream DID filter. Nobody edits connector config by hand.
- **Promotion:** promoting a person starts their daily profile snapshots with no further step.
- **Retirement:** retiring a person stops them, but their history is kept.
- **Health:** each source shows `expected_cadence` against `last_success`. A quiet source fires the P7 watchdog and then the channel-rediscovery event.
- **Coverage, computed.** A nightly job reports, per lab and per source:
  - the share of in-window items attributed to a registered entity;
  - the share of extracted person or org mentions that resolve to the register.
  
  Both are shown on the register page. Coverage below 70% for a lab marks a blind spot (expected for OpenAI and Anthropic on arXiv) and feeds the candidate list. This number is the defence of the key rule in the design doc.

### 4.1b Register discovery: finding what we don't track yet

Sections 4.1 and 4.1a keep *known* entities fresh. Discovery finds new ones. It covers four kinds of entity, and every kind goes through the same funnel:

**discovery source → `candidate` row (with evidence) → dedupe against the register → candidate score → register agent (top-N per daily cycle: enrich, decide, act through write tools) → changelog → reconciler starts fetching.**

Nothing enters the register without passing through this funnel, and every candidate keeps the source that found it. That lets us report which discovery sources actually produce promoted entities.

| Discovers | Source (deterministic unless marked) | Trigger | Becomes a candidate when |
|---|---|---|---|
| **New labs** (not spinouts of tracked people) | Epoch notable-models CSV (`page_diff` CSV mode); HF trending models/orgs; OpenRouter `/api/v1/models` new providers; LMArena / leaderboard diffs `[verify access]`; GDELT and news mentions of "AI lab" plus a funding round | weekly / daily | A new org appears as the developer of a notable or top-k model, or in two or more independent sources within 30 days |
| **Spinouts / stealth labs** | Talent signals on registered people (§4.1 stealth node); SEC Form D (`edgar`); new GitHub orgs joined by registered people; X/Bluesky bios saying "stealth", "building", "founder" | daily + push | Two or more *signal types* on alumni of the same lab (§4.1). One signal alone only logs a talent event. |
| **New key people** | Co-authors of registered people (`scholar`); contributor lists on new cards (PDF event); top committers on lab repos (`github.contributors`); unregistered names in extracted insights; new leaders on team pages (`page_diff`) | event + weekly | The person meets any of the key-rule parts (a)–(d) computed from data, or appears in three or more in-window insights |
| **New channels and identities** of registered entities | `site_map` stream (§4.1a); GitHub `blog` and `twitter_username` fields; links on personal sites; Wikidata P2002/P2037/P496/P4012 for leaders | weekly | Any new URL or handle not already linked to the entity |

**Candidate score: an ordering, not a decision.** It ranks the agent's inbox, so a capped daily budget is spent on the best candidates first.
- **Inputs:** the number of independent discovery sources, whether a tracked entity is linked (a co-author, alumnus or investor of a registered lab), recent output, and exposure relevance (does it touch a ticker in the exposure map).
- The weights start hand-set and are tuned on the agent's accept/reject decisions and the weekly audit labels. The agent decides; this score only orders its inbox.

**Budget and bounds:**
- The register agent works through the top 20–50 candidates a day, within its daily budget.
- Candidates with no new evidence for 60 days expire. They are kept as `retired`, so they are not rediscovered over and over.
- `not_same` judgements stop a rejected identity from returning as a candidate.

**Discovery signals are deterministic; decisions are the agent's.** Each source above already has a connector, and finding candidates is mostly a diff of lists we already fetch (model lists, author lists, contributor lists, sitemaps). The LLM comes in at two points:
1. the extractor naming unregistered entities in insights;
2. the register agent judging, enriching and acting on candidates.

*Agent search is targeted, not open-ended.* The agent may search the web when `coverage_report` shows a gap, for example a lab whose events mostly involve unregistered people. *Rejected:* an open-ended "go find new AI labs" sweep. Its output can't be measured, it repeats itself, and it is biased toward whatever is already famous, which is the opposite of an early signal.

**Eval:** report three numbers each month:
- candidates per source;
- the share promoted;
- **discovery lead time**: for each lab or person promoted in the window, the days between first becoming a candidate and their first major news coverage (GDELT). This shows whether discovery is early or just repeats the news.

### 4.2 Ingest

| Source | Connector | Cadence | Cost |
|---|---|---|---|
| OpenAI and DeepMind RSS, other blog RSS | rss | 30 min | free |
| Anthropic news/research/transparency, Meta AI, xAI, Mistral | crawl (Crawl4AI) | 1 h | free |
| arXiv (cs.CL/LG/AI, filtered to registered authors) | arxiv API + OAI-PMH | daily after announce | free |
| GitHub orgs and people (repos, releases, stars velocity) | github REST + ETag | 1 h | free |
| HF Hub orgs + Daily Papers | hf | 6 h | free |
| X: ~20 org + key accounts | x API, `since_id`, `exclude=replies,retweets` | 2 h, hard credit cap of about €25/mo, **no backfill** | paid (~$15–30/mo steady state) |
| **SEC EDGAR**: Anthropic S-1/S-1A, and 8-K/10-Q filings of CRWV, ORCL, IREN, NBIS, MSFT, AMZN, GOOGL | edgar (full-text search + releases JSON, declared User-Agent, ≤10 req/s) | daily | free |
| **Lab job boards** (Greenhouse confirmed for Anthropic; Ashby for OpenAI `[verify]`) | jobs, a daily snapshot diffed against the previous day | daily | free |
| **Pricing pages, API changelogs and release notes**; OpenRouter `/api/v1/models` | crawl diff + JSON | 6 h | free |
| **GDELT / news RSS**: corroboration and first-mainstream-coverage timestamp | news | 1 h | free |
| S2/OpenAlex enrichment (citations, affiliations) | s2 | daily | free |
| Daily prices for mapped tickers (eval only) | prices (Stooq/yfinance) | daily | free |
| *Stretch:* Bluesky, YouTube talk transcripts | bluesky, youtube | — | free; low marginal signal in 3 months |

- **Why these sources:** research channels show capability and talent. They do **not** show lab growth, financing or compute contracts, and those are BIT's live debate. EDGAR, job boards and pricing pages fill that gap for €0.
- **Backfill:** 90 days, using arXiv bulk/OAI, blog archives, EDGAR and job-board history where available. X is never backfilled: a 90-day backfill alone would cost $45–90.
- **Data in the repo:** we ship X post IDs, derived insights and short quotes, never full post text (X developer terms `[verify]`). Full blog and paper text stays out of git and is rebuilt by a hydrate script.
- **Page diff (v0.6, replaces the v0.5 sidecar option):** we **reimplement changedetection.io's diff mechanics on Crawl4AI** (RC4):
  - Skip when the raw checksum has not changed.
  - Apply `ignore`, `trigger` and `must_not_be_present` text rules per channel.
  - **Line never seen before:** a diff line counts only if it has never appeared in the page's history. Re-ordered blocks and "3 hours ago" timestamps are marked `~` (trivial).
  - Pass the result to the **LLM intent gate** (RC7, triage).
  
  The changedetection.io sidecar stays an option only for pages that need scripted browser steps.
- **EDGAR via edgartools (v0.6, RC3; MIT, pinned):**
  - **What it covers:** live filings feed, 8-K item parsing, S-1/DRS, Form 4, XBRL statements and ticker↔CIK resolution. Our `edgar` connector becomes a thin wrapper that adds cursors, raw capture and budgets.
  - **Form D is added:** private labs (Anthropic, OpenAI, xAI, Mistral US entities) appear on EDGAR **only as Form D raises** until they file an S-1. Form D feeds C10 lab financials.
  - **Ops:** set `EDGAR_IDENTITY` on every worker, or the library blocks on an interactive prompt. Its 9 req/s limit is per process, so it is divided across workers.
  - **As-filed rule (RC2, from TradingAgents):** a fact is taken from the latest filing on or before the as-of date, so a restatement counts only from its own filing date.
- **As-of guard on every read (v0.6, RC1, copied from TradingAgents `date_window.py`):**
  - Tool and connector reads clamp any requested date to the run's as-of date, using half-open UTC windows.
  - Undated items are dropped in historical runs.
  - A source that cannot serve the window returns an explicit **coverage-gap** record ("X unavailable for a..b, which is not evidence of absence") instead of an empty list. Digests and chat must render it as a gap, never as "no news".
- **Dedup:** URL canonicalisation, then content hash, then embedding similarity. The result is **stories**: clusters of items about the same event. A lab post, a tweet thread and a paper about one release become one story with many sources.

### 4.3 Triage → Extract → Verify
- **Triage** (cheap model, batches of 20, constrained labels): `irrelevant | routine | notable | material` with probabilities. About 70–80% of items stop here. This is the main noise gate.
- **Extract** (strong model, structured output, run per story): an `Insight` record with these fields:
  - `type`: capability, release, research, talent_move, strategy, compute_deal, financing (filings, rounds, growth metrics), hiring_shift, safety_event, pricing or open_model
  - `claim`: one sentence
  - `entities`: labs and people, attributed
  - `evidence`: verbatim quotes plus source URLs
  - `novelty_note`
  - `confidence`
  - `technical_detail`: for the AI team
  - `themes`: mapped to the exposure map
- **Verify** (deterministic first):
  1. Every quote must appear verbatim in the stored raw text.
  2. Every entity must exist in the register.
  3. The date must fall inside the window.
  4. The source URL must be stored.
  
  Items that fail go to an LLM judge **from a different model family**, which can fix or drop them with a reason. Unverified claims are never shown.
- **Untrusted-reader isolation (v0.5, from Anthropic's `financial-services` earnings-reviewer):** crawled pages, X posts and PDFs are untrusted input and may contain prompt injection.
  - **Triage and extract are tool-less LLM calls.** They get no MCP, no browser and no write tools, and their output must pass a strict JSON schema: `additionalProperties:false`, length-capped strings, enum types.
  - **Only agents downstream of verify can touch tools:** digests, deep dive and chat. They see verified `Insight` records, not raw page text, except for the deep-dive agent, whose own reads go back through the same reader.
  - **Only the digest agents write** (reports). Alerts are written by code.
  - **Why:** the vendor templates converge on this pattern. No trading or research repo in the benchmark does it.
  - **v0.6 detail (RC10):** Anthropic's reader also limits output to an allowlist of characters, which would mangle verbatim quotes. We keep strict lengths and enums, and instead check each quote as an exact substring of the stored raw text.
- **Gates applied to generated text (v0.6).** Extraction is already protected by the verbatim-quote check. Digests, chat answers and deep dives also generate text, so they get three code-enforced gates:
  1. **Evidence-ID citations (RC11, from FinRobot and paper-qa):**
     - Every evidence quote gets a stable ID `ev-<sha256>`.
     - Writers may cite only IDs from the evidence pack they were given. They never write URLs, and they never write numbers that are not in the pack.
     - Code renders the footnotes (source and date, BIT house style). An invalid ID blocks the associated claim or removes that entire claim and re-lints the output (v5 C6); never strip only the citation.
  2. **Number-drift check (RC12, from FinRobot `report_drift.py`):**
     - Each number is bound to a claim and checked against the matching entity, metric, period, unit and currency in the pack (v5 C6); nearest-number matching is insufficient.
     - ≤1% passes; ≤10% is flagged for review; anything further away counts as fabricated and the sentence is redacted.
     - The parser handles bps, %, $bn/tn and GW/MW. Anthropic's `extract_numbers.py` misreads "150bps" as 1.5e11, which is why we do not copy it.
  3. **Typed verifier (RC13, from OpenAI's `financial_research_agent`):**
     - The cross-family judge returns issues typed `unsupported | contradicted | stale_or_unreleased | other`.
     - URL allow-listing and date cutoffs are checked in code first; the judge only decides support and contradiction.
     - The writer gets one revision. If it still fails, the item is dropped and logged in `suppression_log`.
- **Abstain, don't zero (RC14, from ai-hedge-fund):**
  - Connector and data errors fail loudly and go to ops.
  - An LLM or parse failure on a single item makes that item **abstain**: its feature is missing, not 0, and it is logged. The gates and tier rules treat it as missing; they never impute "not material".

### 4.4 Score (rules, not a trained model)

**Decision (v0.7):** score with **explicit tier rules in a decision engine**, not a trained model.
- **Why not a model:** we have about 150 gold stories, of which roughly 5–10% are material. That is 10–15 positives, which is not enough to fit even a 4-feature logistic regression honestly. The fit would mostly reflect noise.
- **Why not a weighted sum:** hand-set weights would imply a level of precision we have not validated.
- **Instead:** we assign tiers with rules, and order items within a tier by a fixed tie-break. Every rule is a line someone can read and argue with. The labels are spent on **validating** the rules, never on fitting them.

**Who does what:**

| Step | Done by | Output |
|---|---|---|
| 1. Facts | LLM extraction (and the bull/bear review on high-stakes items) | Typed facts only: `type`, source tier, entities, exposure path, cited claims, debate lean. **The LLM never outputs a score** |
| 2. Checks | Code (§4.3) | Claims that fail citation, quote, number or date checks are struck. A failed extraction **abstains**, which is different from scoring "not material" |
| 3. Features | Code | `source_authority` (official lab or filing > staff > third party), `corroboration` (independent sources in the story), `novelty` (1 − max cosine similarity to the last 90 days), `exposure_hit` (holding / theme / none, from §4.1). All deterministic and cached by content hash |
| 4. Gates | ZEN decision table `gates.json` | Drop when: no verified citation, extraction abstained, near-duplicate of a story already covered, or outside the window. Each drop is written to `suppression_log` with the row that fired |
| 5. Tier | ZEN decision table `materiality.json` | `critical / high / medium / low`, computed from type × source tier × exposure × novelty. **Each row carries a one-line rationale**, which is shown in `why_flagged` |
| 6. Order inside a tier | Code | Fixed tie-break order: corroboration, then novelty, then recency. No weights |
| 7. Route | ZEN decision table `routing.json` (§4.5) | Tier × audience lens → alert / digest / suppress, with daily caps and the downgrade-only risk table |

**Example rows from `materiality.json`:**

| type | source | exposure | novelty | tier | rationale |
|---|---|---|---|---|---|
| talent_move (tier-1/2 person) | official or corroborated ≥2 | holding or theme | any | critical | Key-person risk or a new competitor; BIT reacts to these within days |
| compute_deal, financing | filing or official | holding | any | critical | Direct revenue line for a public supplier |
| capability jump (model card, eval) | official | theme | ≥ 0.4 | high | Can threaten a moat or confirm a thesis |
| open_model beating the price-performance frontier | official or repo | AI stack | ≥ 0.4 | high (AI team) | Adopt or trial candidate |
| paper | staff only | none | any | low | Kept for the trend radar, not for alerts |

**Why a decision engine (GoRules ZEN, JDM):**
- It is MIT-licensed, written in Rust, and called from Python (`zen-engine`). We use only the open-source engine, with rules stored as JSON files in `config/rules/`.
- **The same inputs always give the same output.** The hash of each rules file is part of `score_version`.
- **`why_flagged` comes from the engine's trace** (the rows that fired), not from an LLM writing an explanation after the fact.
- A PM can read a decision table. Rule changes are diffs in git and go through the trial ledger.
- **Rejected:** json-logic (no decision tables), Drools / DMN (JVM, too heavy), OPA/Rego (built for access policy). **Fallback:** the same tables as YAML evaluated by about 50 lines of Python. The engine is a convenience, not a dependency we can't drop.

**Validation without training data** (details in §8.3 and §8.7):
- **Hand labels, used for checking only:** about 100 items, labelled by me with the two-family LLM jury as the second rater. They are never used to tune rows. We report precision@10 and NDCG@10 per audience against three baselines: recency only, engagement only, and seed-corpus similarity (below).
- **Outside proxies that confirm importance after the fact:**
  - mainstream coverage arriving later (lead time in days);
  - event-study |AR| on the public partners and suppliers in the exposure map;
  - adoption 2–4 weeks later for AI-team items (GitHub stars, HF downloads, OpenRouter share).
  - The test is that higher tiers show larger proxy values (Spearman correlation between tier and proxy, permutation test).
- **Sensitivity check:** move each row's boundary (novelty cut-off, source tier, corroboration count) up and down one level, and recompute the top-20. We report Kendall τ against the base ranking. A high τ means no single judgement call drives the result, which is our answer to "why these rules". A row the ranking is sensitive to is flagged for review.
- **Baseline: seed-corpus similarity (RC18, from zotero-arxiv-daily):**
  - Time-decayed embedding similarity to a seed set of BIT's thesis texts (T1–T16) and lab-linked papers. It is the strongest cheap relevance ranker in open source, so beating it is a fairer test than beating recency alone.
  - **Formula:** `score = 10 · normalise(Σ_s w_s · cos(item, s))`, with `w_s ∝ 1/(1 + log10(rank_s + 1))`, where rank 0 is the newest seed.
  - Seed embeddings are cached in pgvector. The method is reimplemented from the idea, because the source is AGPL.
- **If the rules do not beat the baselines,** we ship the simpler ranker and say so.

**Changing rules: the trial ledger (RC22, the RD-Agent loop with one change):**
- Every change to a rule row, a cut-off or a prompt version is a row in `trials`: hypothesis → rules hash → metric on the validation set → decision.
- **The decision is code:** a change is accepted only if the bootstrap CI lower bound beats the current champion. The LLM never decides this, whereas RD-Agent lets it.
- The trial count is reported next to every headline metric, because it is the multiple-testing denominator.
- **Decay watch per type (P2, from inalpha / AlphaForge):** we track a rolling 8-week hit rate per `Insight.type`, measured as follow-ups confirmed and event-study |AR|. A decaying type becomes a **proposed** tier change in the trial ledger. It is never applied silently.
- **Later, not now:** once feedback has built up (thumbs, mutes, items acted on), a fitted model can be tested as a trial against the rules. It is an option to test, not the starting point.

**Contributor score, same approach:**
- Tier rules: founder or research lead; core credit on a model or system card in the window; output in the window (papers, repos, releases).
- Within a tier, ordered by recency-weighted output, then attention (citation and star velocity), normalised within each lab.
- Validated against **core-contributor credits on model and system cards released in the window**, which the rules do not use as an input when a card is held out.

### 4.5 Route, alert, digest

| | Investment team | AI team |
|---|---|---|
| Lens | "What does this mean for our positions?" | "What should we adopt or investigate?" |
| Alert when | tier critical, or tier high **and** exposure hit on a holding or theme (either direction, including moat threats); always for type in {talent_move of a tier-1/2 person, compute_deal, financing, safety_event, pricing shock} | tier high or above **and** type in {open_model, eval/orchestration technique, pricing/API change, agent SDK} relevant to Aion's stack |
| Format | Event, then why it matters (mechanism), then tickers ± direction, then thesis touched (supports / challenges, from `theses.yaml`), then **action** (§4.9), then confidence, then sources | What it is, then how it compares (cost, benchmarks, licence), then adopt / trial / ignore, then effort and **how to try it**, then sources |
| Digest | Weekly, Monday 07:00 Berlin, plus alerts | Weekly, Friday, plus alerts |

- Digests are written by **agents** (`frontier_pm_digest`, `frontier_ai_digest`) over the week's top-k verified insights. They may only cite insight IDs and those insights' sources.
- **The PM digest copies BIT's house format:**
  - a short memo with numbered footnotes, each giving the source and its date, the way their 6 Nov 2026 update cites "Financial Times, 30.10.2026";
  - a header block of 2–4 key figures (e.g. "$1.25tn OpenAI target valuation after round cut");
  - optionally rendered in German, since all of BIT's public research is German-first.
  
  Footnotes come from insight evidence, so they are verified, not generated.
- Alerts are deterministic rules in the ZEN table `config/rules/routing.json` (§4.4), with a per-audience daily cap and coalescing per story. The engine trace is stored in `why_flagged`.
- **v0.6 additions:**
  - **PM digest skeleton (RC30, from Anthropic's `morning-note` skill):** the footnoted memo follows the structure below, and every bullet cites evidence IDs (§4.3).
    1. **Top call**: one item.
    2. **What changed at the labs**: each item with "our take".
    3. **Coming up**: catalysts and follow-ups due.
    4. **Ideas**: each with its falsifier.
    5. **Coverage gaps**: from RC1.
  - **"Nothing material" is a valid output (RC26, from Dexter's heartbeat).**
    - If nothing reaches the tier the audience needs, the digest says so in one line, with the counts of what was suppressed.
    - Alerts add a 24-hour duplicate guard per (story, audience) and quiet hours (Berlin night) that hold non-urgent alerts until 07:00.
  - **Send ledger and story timeline (RC25, idea from TrendRadar):**
    - `alert_sends` uses UNIQUE `(replay_namespace, insight_id, revision, audience, channel)` plus a transactional delivery outbox (v5 C2); rule edits cannot create an accidental resend, and corrections get separate deliveries.
    - `story_timeline` keeps each story's rank, source count, first-seen and last-seen per run. "New", "rising" and "fading" markers are computed from it.
  - **Shrink-only caps (RC27, from ai-hedge-fund `risk/limits.py`):** caps and quiet hours can only drop or delay an alert, never add one. Each clamp writes a `suppression_log` row with the rule that fired.

### 4.6 Product surface (spec item 7; v0.2 had one line)

**The full UI design now lives in [UI_DESIGN.md](UI_DESIGN.md)** (screens, components, API contracts, visual system, build order). The table below is the short version.

The spec asks for "light, not polished". We design for the two users' daily loop, not for coverage. One React app (ather frontend) has an **audience switch** (PM / AI team) at the top, like the Private/Professional toggle on BIT's site. The switch changes ranking, thresholds and the alert format, not the data.

| Page | What the user does there | Built from |
|---|---|---|
| **Today** | Reads new alerts for their audience, each with its action block; gives a thumbs up/down with a reason | `alerts`, `why_flagged`, `feedback` |
| **Insight** | Checks *why* something was flagged and verifies it in under a minute: claim, why-flagged panel, verbatim quotes linked to sources, story timeline, exposure path, follow-up status | §4.7, §4.9 |
| **Lab** | Sees what a lab did in 12 weeks: timeline by type, KPI tracker chart, top contributors, people moves, tickers graded | §4.8 |
| **Register** | Browses labs and people, identity confidence, coverage gaps, the weekly agent changelog with rationale and one-click revert | §4.1 |
| **Reports** | Reads past digests, each claim linked to an insight | §4.5 |
| **Filtered** | Sees what the noise gate dropped and why; rescues a false negative (becomes a gold label) | §4.7 |
| **Run** | Watches or replays a digest or deep-dive agent run | ather traces |
| **Ops** | Checks freshness, failures, spend | §8a |

**Run view layout:** it copies BIT's own "AI Agent" widget ([../research/10_bitcap_site_dashboards.md](../research/10_bitcap_site_dashboards.md) §3):
- sources with latency
- the plan and tool-call trace (ms, rows)
- generated artefacts with three key results and a verdict badge

Their PMs already read that layout, and ather already records the trace. The visual style (dark panels, mono labels) is reused cheaply; polish is not a goal.

**Rejected:** a dashboard of charts as the home page. PMs act on events, not aggregates, so the home page is a ranked feed.

### 4.7 Why-flagged and suppression (signal vs noise, made visible)
- **`why_flagged`** (one row per insight × audience, written by `explain.py` at scoring time and never rebuilt later) holds:
  - the tier, the score version (rules-file hashes) and the feature values;
  - the engine trace: the gate, materiality and routing rows that fired, each with its rationale;
  - the exposure path `lab → mechanism → ticker (±, held?)`;
  - the thesis touched;
  - corroboration: sources in the story, and the first-seen vs first-mainstream timestamps (lead time).
  
  The UI renders it as-is. Because it is stored, the as-of replay can show *why it was flagged then*, even after the model changes.
- **`suppression_log`** records every story that stops before an alert:
  - stage: triage, verify, gate, tier too low for the audience, cap, coalesced or muted;
  - the reason and the ZEN row that fired.
  
  The **Filtered** page lists them. "Rescue" turns an item into a gold label for D6 feedback. This is how we show the noise gate works, and it gives the reviewer a direct answer to "did it keep the noise out?"
- **Noise budget per audience:** target ≤ 3 alerts a day for PMs and ≤ 5 a week for the AI team. The routing table's caps enforce it; changes to which tiers alert go through the trial ledger (§4.4, §4.9). We report the share of alerts kept.

### 4.8 Trends and lab KPIs (spec: "recency and trend matter")
Single events miss slow shifts. Two deterministic jobs run over stored insights; they make no LLM calls, except a one-line summary when a trend fires.
- **Theme radar** (`trends.py`, weekly):
  - **What it counts:** insights per `(theme × lab)` per week, weighted by novelty.
  - **When it fires:** the 4-week sum has z ≥ 2 against the 12-week baseline, **and** at least 2 labs are involved.
  - **What it emits:** an `Insight(type=trend)`, e.g. "KV-cache compression from 3 labs in 4 weeks → HBM/flash demand (MU, SK Hynix, +)".
  - **Why it matters:** cross-lab convergence is the signal that reaches the semiconductor chain BIT holds.
- **Priority (v0.4): lab financials and the compute-contract ledger below are P0, not P1.** They are the exact facts behind BIT's 6 Nov 2026 calls, set out in its "Frontier Labs" section:
  - the OpenAI round cut from $30bn to $20bn;
  - Anthropic's quarterly growth slowing from over 140% to about 45%;
  - the S-1 growth warning;
  - IREN's Anthropic contract terms.
  
  BIT took 7–22 days to act publicly on them ([../research/11_bit_capital_deep.md](../research/11_bit_capital_deep.md) §1).
- **Lab compute-contract ledger** (`kpis.py`, table `lab_compute_contracts`):
  - **Fields per contract:** lab, counterparty (cloud, neocloud, chip vendor), MW/GW, total $, $/MW, duration, prepaid %, site, power status, start date. Each field carries a source and `kind` (reported / estimate).
  - **Fills from:** extraction (`type=compute_deal`), EDGAR 8-K/10-Q of the counterparties, and lab and partner press pages.
  - **Mapping:** each contract maps to tickers through `exposure_edges`, e.g. IREN↔Anthropic/MSFT, AMZN↔Anthropic, ORCL↔OpenAI, Nscale↔MSFT, CRWV/NBIS↔labs.
  - **Alerts:** a new contract, a changed term, a delivery delay (as with Nscale/MSFT), or a cancellation. Each one routes to thesis T3 ("financing quality").
- **Lab KPI tracker** (`kpis.py`, daily) applies the shape of BIT's own "KPI-Forecasts" widget to private labs.
  - **Series per lab:**
    - revenue run-rate and QoQ growth
    - funding rounds (size, valuation, and cuts to either), cash, S-1 / 10-Q changes
    - contracted compute (GW, $), summed from the contract ledger above
    - open roles by team (job-board snapshots)
    - API price per Mtok for the flagship model
    - release cadence
  - **Each point** carries `kind ∈ {reported (filing / lab), estimate (press)}`, a source and `available_at`.
  - **Fills from:** extraction (`type ∈ {financing, compute_deal, pricing}`) and the job-board and page-diff connectors.
  - **Alerts on:**
    - a reported value that differs from the last press estimate by more than X%;
    - a hiring-velocity break, which is a lead indicator for strategy shifts.
  - **Nowcasting is a stretch goal:** it is not defensible with three months of data.

### 4.9 Actions, follow-ups and feedback ("actionable" per the spec)
- **Action block (required on every alert):**
  - PM:
    - `expectation_delta`: consensus view → new evidence
    - `holdings` affected, with direction
    - `suggested_step ∈ {review sizing, add to Devil's Advocate agenda, watch for confirmation, no action: context only}`
    - for holdings above 5% NAV, the strongest counter-reading
    - **(v0.5) `forecast`:** `{direction ∈ {+,−}, ticker or basket, horizon ∈ {5d, 20d}, p ∈ [0.5, 0.95]}`, frozen at send time. This makes each alert a dated probabilistic claim (Prophet Arena / FutureX pattern), graded by Brier score in §8.10c.
    - **(v0.5) `falsifier`:** one line on what observable event would prove the reading wrong, e.g. "S-1/A shows Q3 growth ≥ 40% QoQ". It is borrowed from OpenAlice's thesis issues. When it can be observed, it also opens a follow-up automatically.
  - AI team: `verdict ∈ {adopt, trial, ignore}`, `effort`, `how_to_try` (repo, model ID, or a 3-line snippet).
  - **Check:** the extractor fills these; verify checks that tickers come from the exposure map and repos or models exist.
- **Thesis seed (v0.4):** `theses.yaml` starts with BIT's 16 current lab-linked public theses, T1–T16 in [../research/11_bit_capital_deep.md](../research/11_bit_capital_deep.md) §2. Examples: "compute is the binding constraint", "financing quality separates winners", "memory/NAND is strategic", "safety shifts the mix to memory, storage and security", "Chinese open models pressure US lab margins".
  - Each thesis lists its supporting and challenging signal types and the tickers they touch.
  - We seed only BIT's public theses. That is defensible, shows we read their material, and stops us inventing the client's views.
  - `route.py` tags each PM alert *supports* or *challenges* one thesis or more. An alert that touches no thesis needs one tier higher to fire (a routing-table row).
  - **Thesis-tracker format (v0.6, RC31, from Anthropic's `thesis-tracker` skill):**
    - Each thesis holds `pillars[]`, `invalidating_risks[]` and `conviction ∈ {low, med, high}`.
    - `insight_theses` records the **impact on each pillar** (`strengthen | weaken | neutral`) instead of a single supports/challenges flag.
    - A thesis page shows the dated update log and a scorecard: pillars strengthened or weakened over the last 4 and 12 weeks.
    - The update log is written by code from verified insights, not by an LLM.
- **Settled decision log (v0.6, RC19, from TradingAgents `memory/log.py` + `settlement.py`):**
  - Every PM alert with a `forecast` is appended to a decision log with a `resolution_date`.
  - A settlement job fills in realised abnormal return and the forecast outcome once that date passes.
  - The weekly PM digest gets a short **"what we got wrong"** section from settled misses.
  - Lessons are read **as-of**, so a replay never sees settlements from its own future.
- **Follow-ups:** an alert may open `followups(insight_id, expectation, check, due_at)`, e.g. "Anthropic S-1/A with Q3 numbers by 30 Nov".
  - **Matching:** new insights are matched against open follow-ups (same entity, type, and an embedding match), which resolve them as `confirmed | refuted`. Past `due_at` they become `expired`.
  - **Payoff:** this turns alerts into checkable predictions and feeds the §8.10 thesis-review table for free.
- **Feedback:**
  - **Inputs:** 👍/👎 with a reason code (`not new`, `wrong ticker`, `not material`, `wrong person`), plus mute rules per lab, type or person.
  - **Weekly job:** feedback is added to the validation labels. Rows that feedback keeps contradicting become **proposed** rule changes in the trial ledger, and code accepts or rejects them.
  - **Limit:** nothing is trained on feedback inside the window. There are too few labels, and it would contaminate the eval.

### 4.10 Interfaces out (fits BIT's stack)
BIT's AI team builds **Aion** on Anthropic Managed Agents and Claude Code, with data on AWS and Databricks ([../research/01_bit_capital.md](../research/01_bit_capital.md)). The insight base must be usable outside our UI:
- **Frontier MCP server** (`mcp_server.py`, read-only): exposes `search_insights`, `get_alerts(audience, since)`, `lab_timeline`, `person`, `exposure(ticker)`. It reuses the `tools/frontier_tools.py` wrappers. Aion or a PM's Claude Code can ask "what changed at Anthropic this week that touches AMZN?" with cited answers.
- **REST** (read API) plus an **outbound webhook** per alert, signed with HMAC.
- **Nightly Parquet export** of insights, alerts, scores and evidence, laid out for S3/Databricks (stretch).
- **MCP hardening (v0.6, RC44, from Vibe-Trading `mcp_server`, TrendRadar MCP and OpenBB):**
  - **Response shape:** every tool returns `{ok, data, coverage_gaps, as_of, evidence_ids}`.
  - **Limits:** a `cap_rows` limit applies to every list tool.
  - **Access control:** a deny-prefix middleware blocks internal or admin tools, and a host/origin guard covers the HTTP transport.
  - **Read-only:** each tool declares `readOnlyHint`, and all of ours are read-only.
- **OpenBB:** a dependency was rejected (RC45). Its default install no longer ships yfinance or FMP, and its dependency tree is heavy. Its MCP server may run as an isolated sidecar for the chat and deep-dive agents only.
- **Rejected:** pushing into BIT's systems directly. We have no access, and a pull interface keeps us decoupled.

## 5. Agents vs deterministic code

| Step | Choice | Why |
|---|---|---|
| Fetch, dedup, cluster, verify, score, alert rules | **Code** | Must be repeatable, testable, free and replayable as of a past date |
| Triage, extraction | **LLM calls** (no agent loop) | Reading comprehension at volume; structured output; bounded cost |
| Identity matches below threshold | Register agent `judge`/`merge`; a merge needs a strong anchor or cross-family agreement | Ambiguous cases only; logged and revertible |
| Register: bootstrap, discovery, promotion, channels | **Agent owns it** (`frontier_register_agent`), acting through write tools that check their own input | Judgement over messy pages and relevance. No human configuration. Reproducible because backtests replay the changelog, not the agent. |
| Key-rule features, evidence checks, dedupe, caps, versioning | **Code** | The agent's guardrails and senses; deterministic so they can be tested |
| Digests | **Agent** (scheduled, P1 `target_kind=agent`) | Synthesis across insights, tailored per audience |
| Deep dive on an alert | **Agent** with MCP (GitHub, HF, XMCP opt-in) + browser-service | Open-ended follow-up: "what else has this person shipped?" |
| Chat "ask the analyst" | ather supervisor → `frontier_analyst` | Q&A over the insight DB using tools |
| Scoring tiers and routing (ZEN rules), why-flagged, suppression log, trend radar, KPI series, follow-up matching | **Code** | Must be explainable and replayable; an LLM explanation written after the fact would not be the real reason |
| Action block (suggested step, how to try) | **LLM**, inside extraction, checked by code | Needs judgement, but every ticker, repo and model ID it names is checked against the exposure map or the platform API |

## 5a. Prior art: how open-source agents do fund management, and where we sit (v0.5)
Full benchmark: [../research/12_github_agent_prior_art.md](../research/12_github_agent_prior_art.md). It covers ~120 repos across 7 lanes; the raw tables are in `research/agent_prior_art/`.

- **What exists:**
  - **Decision engines** that start from a ticker the user supplies. Examples: TradingAgents (122k★), ai-hedge-fund (65k★) and FinRobot. They follow an analysts → bull/bear debate → trader → risk → PM flow.
  - **Research copilots.** Examples: Anthropic financial-services, Dexter, the OpenAI financial_research_agent.
  - **Digest bots.** Examples: daily_stock_analysis (71k★), TrendRadar (64k★), zotero-arxiv-daily. They rank by LLM relevance or popularity.
- **What none of them does:** go from event discovery to entity resolution (person/lab/model), then ticker exposure, then a **validated** score, then an audience-specific alert. That chain is this design.
- **What the evidence says about agent P&L:**
  - Live arenas (DeepFund, Agent Market Arena, LiveTradeBench, AI-Trader) and a 20-year survivorship-free re-test (FINSABER) show LLM agents rarely beat buy-and-hold.
  - Short-window Sharpe ratios such as TradingAgents' 5.6–8.2 do not survive.
  - **This is why §8 claims lead time, calibration and citation quality, not P&L.**
- **Where we converge with the field:**
  - "The LLM proposes, code decides." The largest repos made this change in their 2026 rewrites.
  - The vendor shape: an orchestrator over depth-1 sub-agents, read-only MCP, `{claim, source}` intermediates, a verifier, and human sign-off.
  - Two model tiers.
- **Where we are ahead:** verbatim-quote verification; a pre- vs post-cutoff split with a recall probe and an anonymisation ablation; a rules-based score with a sensitivity check, tested against baselines; entity resolution; outputs per audience; $ per kept alert.
- **What we borrowed:**
  - isolated untrusted reader (§4.3)
  - similarity-to-seed baseline and decay watch (§4.4)
  - forecast plus falsifier (§4.9)
  - Brier calibration and debate ablation (§8.10c–d)
  - response cache and run fingerprint (§8a)
- **What we rejected:**
  - Persona investor agents: a weak prior and heavy on tokens.
  - Trader and risk-team role-play: we do not trade.
  - Self-reported Sharpe tables.
  - Vendor codebases (AWS AVA, Databricks Agent Bricks, Azure InvestAI): too heavy or locked to one cloud.

## 5b. Component adoption map (v0.6)
This is the code-level result of reading 18 repos. The full catalogue, with file paths, mechanics and pitfalls, is in [../research/13_repo_components.md](../research/13_repo_components.md); per-repo notes are in `research/agent_prior_art/deep/`.

**Adopt modes:**
- **dep**: added as a dependency.
- **copy**: code vendored with attribution (Apache-2.0 and MIT only).
- **re**: idea reimplemented. This is mandatory for GPL/AGPL sources (TrendRadar, zotero-arxiv-daily) and for Dexter, which has no LICENSE file.

| Stage | Component (source) | Mode | Pri |
|---|---|---|---|
| Ingest | RC1 as-of date guard and coverage-gap record (TradingAgents) | copy | P0 |
| Ingest | RC2 as-filed EDGAR facts (TradingAgents) | copy | P0 |
| Ingest | RC3 edgartools, adding Form D (edgartools) | dep | P0 |
| Ingest | RC4 page-diff mechanics: never-seen-line, `~` for trivial changes (changedetection.io) | re | P1 |
| Ingest | RC5 search-provider fallback for the deep-dive tool (daily_stock_analysis) | copy | P1 |
| Triage | RC7 LLM intent gate, fails open, BM25-trimmed (changedetection.io) | copy | P0 |
| Triage | RC8 BM25 pre-filter at ≥0.5×best (GPT-Researcher) | copy | P1 |
| Extract | RC10 locked-down reader, with a substring quote check (Anthropic FS) | copy | P0 |
| Extract | RC14 abstain, don't zero (ai-hedge-fund) | copy | P0 |
| Extract | RC16 schema fields `one_sentence`, `time_sensitivity`, `data_limitations` (daily_stock_analysis) | re | P1 |
| Verify (generated text) | RC11 evidence-ID citations (FinRobot, paper-qa) | copy | P0 |
| Verify (generated text) | RC12 number-drift check (FinRobot) | copy | P0 |
| Verify (generated text) | RC13 typed verifier (OpenAI) | copy | P0 |
| Score | RC18 seed-similarity baseline (zotero-arxiv-daily) | re | P1 |
| Score | RC22 trial ledger with code-decided promotion (RD-Agent) | re | P1 |
| Score | RC21 t-stat reweighting for the decay watch (ai-hedge-fund) | re | P2 |
| Route / alert | RC25 send ledger and story timeline (TrendRadar) | re | P0 |
| Route / alert | RC26 "nothing material", 24-hour duplicate guard, quiet hours (Dexter) | re | P0 |
| Route / alert | RC27 shrink-only caps (ai-hedge-fund) | copy | P1 |
| Route / alert | RC28 hash-chained `frozen_alerts` and `audit_log` (ai-hedge-fund) | copy | P1 |
| Route / alert | RC29 Apprise (changedetection.io) | dep | P2 |
| Digests | RC30 morning-note skeleton (Anthropic FS) | copy | P0 |
| Digests | RC31 thesis-tracker pillars (Anthropic FS) | copy | P0 |
| Digests | RC19 settled decision log feeding "what we got wrong" (TradingAgents) | copy | P1 |
| Digests | RC37 prefetched data pack: agents never fetch numbers themselves (Vibe-Trading) | re | P1 |
| Agents (deep dive, chat) | RC32 deepagents runtime with our own OpenRouter `cache_control` middleware | dep | P1 |
| Agents (deep dive, chat) | RC33 supervisor with parallel researchers, fixing its swallowed-error bug (open_deep_research) | copy | P1 |
| Agents (deep dive, chat) | RC34 scored contexts: top-5, refuse when empty (paper-qa) | copy | P1 |
| Agents (deep dive, chat) | RC35 loop control: ≤3 calls per tool, 70% similarity warning, JSONL scratchpad (Dexter) | re | P1 |
| Agents (deep dive, chat) | RC48 evidence store: harness-assigned IDs, `prev:eN.path` value passing, lineage, compaction leaves a pointer (Trading-R1 `runtime/evidence.py`) | copy | P1 |
| Agents (deep dive, chat) | RC49 `Provenance{source, subject, as_of, method}` on every tool result; grounding rules (snippet ≠ evidence, reported vs projected, cause before move) (Trading-R1) | copy | P1 |
| Digests | RC50 deterministic digest lint: sections, conclusion and falsifier per PM item, ≥1 evidence ID per bullet (Trading-R1 structure reward, used as a gate) | re | P1 |
| Eval | RC46 volatility-adjusted forward outcome label with fixed buckets (Trading-R1, look-ahead fixed) | re | P0 |
| Eval | RC47 PM-cost asymmetric matrix next to Brier (Trading-R1) | re | P1 |
| Eval | RC51 source-dropout robustness probe (Trading-R1) | re | P2 |
| Eval | RC38 rubric judge where any contradiction scores 0 (Dexter) | re | P0 |
| Eval | RC23 blind prompts for the anonymisation ablation (ai-hedge-fund) | re | P1 |
| Eval | RC24 run card with a training-window overlap flag (Vibe-Trading) | re | P1 |
| Eval | RC20 direction calibration: clamp only after n≥30 (daily_stock_analysis); its flat ±2% band is replaced by the RC46 volatility-scaled neutral zone | copy | P1 |
| Eval | RC39 groundedness evaluator (open_deep_research) | copy | P1 |
| Eval | RC40 trajectory eval cases (ADK) | re | P2 |
| LLM gateway | RC41 response cache with date-free prompts (ai-hedge-fund) | copy | P0 |
| LLM gateway | RC15 truncated-reply handling (Vibe-Trading) | copy | P0 |
| LLM gateway | RC42 cost from OpenRouter `usage.cost` (GPT-Researcher fallback) | re | P0 |
| LLM gateway | RC43 budget degrades with `skip_llm` (changedetection.io) | re | P0 |
| MCP out | RC44 envelope, `cap_rows`, deny-prefix, read-only hints | re | P1 |

**What this changes in the plan:**
- **EDGAR:** the `edgar` connector wraps edgartools rather than calling SEC endpoints itself.
- **Page diff:** changedetection.io's mechanics are reimplemented in our `page_diff`. A sidecar is used only for pages that need scripted browser steps.
- **Agent runtime:** digests, deep dives and chat run on deepagents over LangGraph 1.0, inside ather.
- **Verify:** it now gates generated text as well as extraction (§4.3).

**Code-level lessons we take on board.** Each of these is a bug we found in the source, and each becomes a test in our CI:
- **Guardrails that never run.** Anthropic's `orchestrate.py` handoff regex never fires, and its deploy script drops `output_schema`. *Test:* every guardrail, including schema and isolation, has a test that fails if it is bypassed.
- **Swallowed errors.** open_deep_research has `except … or True`. *Test:* failure paths raise.
- **Citations taken from URLs visited, not from IDs cited** (GPT-Researcher). *Fix:* RC11.
- **The LLM promotes its own experiment** (RD-Agent). *Fix:* RC22.
- **Labels that look ahead, and evidence rewards that only check format** (Trading-R1, arXiv 2509.11420). Its printed label is a trailing return described as forward. Its quantile cut-offs use the full sample. SEC filings are mapped to whole reporting windows. A fabricated quote passes its evidence reward. Its "held-out" window sits inside the training span. *Rules:*
  - Every eval label has a unit test proving it uses only data at t or later for the outcome, and only data at t or earlier for normalisation.
  - Quotes are checked as substrings of the source, never by formatting.
- **README promises the code does not keep.** Dexter's phases and FinRobot's debate are described but not implemented. *Rule:* the design doc describes only what is built and links each claim to a file path.

## 6. Models (via ather's OpenRouter catalog; one env var per role)

| Role | Default | Fallback | Notes |
|---|---|---|---|
| Triage | Claude Haiku 5.5 ($0.10 / $0.50 per M) | DeepSeek flash (ather default) | Batched, cached system prompt |
| Extraction | Claude Sonnet 5.5 ($2 / $10 per M) | GPT-class mid tier | Structured output; quotes checked verbatim in code (see below) |
| Verify judge / jury | Two families other than the extractor's (e.g. Gemini and GPT) | — | Avoids preference leakage; doubles as the second rater for the gold set |
| Digests / deep dive | Claude Sonnet 5.5 | Opus 5.5 for the monthly PM review | Low volume |
| Register agent | Claude Sonnet 5.5 (multi-hop browsing, tool use) | GPT-class mid tier via OpenRouter | Daily cycle plus events; the second opinion on core, merge and stealth comes from another family (Gemini) |
| Embeddings | text-embedding-3-small | — | Dedup and novelty |

- **Routing decision:** backfill triage and extraction call **Anthropic directly through Message Batches**, which is 50% off and has no latency need. OpenRouter is kept for fallbacks, the judges from other families, and interactive agents. Sending everything through OpenRouter would forfeit the batch discount (`[verify OpenRouter batch support]`).
- **Citations vs structured outputs:** Claude's native Citations feature cannot be combined with `output_config.format` (it returns a 400). We chose schema-valid JSON plus a deterministic verbatim-quote check over native citations with free-text parsing.
- **Cost estimate** (to be formalised in `cost_model.py` with sourced unit prices), assuming ~15k items over 90 days and ~1k notable stories extracted:

  | Line item | Estimate |
  |---|---|
  | Triage | ~$2–3 |
  | Extraction | ~$20 list price, ~$10 batched |
  | Judges, digests, evals | ~$10 |
  | Register agent: bootstrap ~$5–15, then daily cycle capped at **$1/day** during the pilot (~$15 for two weeks) | ~$20–30 |
  | **LLM total** | **~$55–65** |
  | X steady state | ~$15–30/mo (the main budget risk, so hard-capped, no backfill) |
  | Everything else | €0 |

## 7. Data model (new tables)
- `labs`, `lab_channels`, `people`, `identities`, `affiliations`, `exposure_themes`, `exposure_tickers` (with `direction`)
- `register_membership` (status, reason, bitemporal), `claims` (provenance, confidence, status active/superseded/locked), `resolution_judgements`, `exposure_edges` (parent/economic, weight, disclosed flag), `register_changelog` (every agent write: tool, args, evidence, rationale, model, prompt version, check result, reverted_by), `register_audit` (weekly sample labels)
- `job_snapshots`, `page_snapshots` (daily diffs of job boards and pricing/changelog pages), `filings`
- `eval_events` (calibration, held-out and BIT-mentioned sets, with `source`, `event_date`, `first_public_at`, `bit_acted`), `ticker_prices` (eval only)
- `replay_runs`, `replay_alerts` (simulated clock, prompt/model version) and `frozen_alerts` (forward test, committed daily)
- Point-in-time fields on `items`: `published_at`, `first_seen_at`, `available_at`
- `sources`, `source_cursors`, `raw_items` (payload, hash, fetched_at), `items` (normalised), `stories`, `story_items`
- `insights`, `insight_evidence`, `insight_entities`, `insight_scores` (features + version), `contributor_scores`
- `audiences`, `alerts`, `digests`, `digest_items`, `feedback` (thumbs up/down, reason codes)
- Platform tables: `schedules`, `schedule_runs`, `mcp_servers`, `notifications`, `dead_letters`, `gold_labels`
- **v0.3:**
  - `why_flagged` (insight × audience, features, rule, exposure path, score version)
  - `suppression_log` (story, stage, reason, score)
  - `theses` + `insight_theses` (supports/challenges)
  - `lab_kpis` (lab, metric, value, unit, kind reported/estimate, source, available_at)
  - `lab_compute_contracts` (lab, counterparty, MW, total $, $/MW, duration, prepaid %, site, power status, start date, kind, source, available_at)
  - `bit_positions` (source 13F / report / factsheet, as_of, filed_at, ticker, shares, bought, sold) and `bit_reactions` (event, BIT output, date), both for eval only
  - `followups` (expectation, check, due_at, status)
  - `mute_rules`
  - `llm_calls` (prompt version, model, tokens, $, latency, outcome)
  - `budgets`
  - `audit_log` (alert shown or exported to whom)
- **v0.5:**
  - `alert_forecasts` (alert, direction, ticker or basket, horizon, p, frozen_at, graded_at, realised_ar, brier)
  - `alerts.falsifier`
  - `llm_cache` (role, model_id, prompt_version, prompt_sha256, response, created_at)
  - `run_fingerprints` (run, kind pipeline/replay/eval, sha256, components json)
  - `type_hit_rates` (type, week, hits, n, weight_applied)
- **v0.6:**
  - `insight_evidence.evidence_id` (`ev-<sha256>`, stable)
  - `alert_sends` (UNIQUE replay_namespace, insight_id, revision, audience, channel); delivery outbox (v5 C2)
  - `story_timeline` (story, run, rank, n_sources, first_seen, last_seen)
  - `decision_log` (alert, forecast, resolution_date, realised_ar, outcome, settled_at)
  - `trials` (hypothesis, config hash, metric, CI, decision, decided_by=code)
  - `thesis_pillars` plus `insight_theses.pillar_impact`
  - `coverage_gaps` (source, window, reason)
  - `prev_hash` / `row_hash` on `frozen_alerts` and `audit_log`

## 8. Evaluation
1. **Gold set:** about 150 stories, stratified by source and type, labelled material / notable / noise plus the audience.
   - I label all of them.
   - The second rater is the two-family LLM jury.
   - We report kappa between me and the jury, and say plainly that it is not two humans.
2. **Extraction:**
   - field-level precision against hand-checked insights
   - **quote-verification rate** (target ≥ 98%)
   - ALCE-style citation precision
3. **Scoring:** NDCG@10 and precision@10 per audience on the hand-labelled validation set, compared with baselines (recency only; engagement only; seed-corpus similarity). Plus the rule sensitivity check (Kendall τ of the top-20 under ±1-level boundary shifts) and tier-vs-proxy Spearman correlation (§4.4). Labels are never used to tune rules.
4. **Event sets** (from [../research/05_review.md](../research/05_review.md) §3.1 and §3.4; contamination rules from [../research/06_evals.md](../research/06_evals.md) §4):
   - **Calibration:** 12 historical events with known market reactions, used to check the tier rules and the exposure map. Examples: DeepSeek-R1 (NVDA −17%), the OpenAI–AMD and OpenAI–Broadcom deals, IREN–Microsoft, and the Anthropic Cowork software sell-off.
     - These events are **before the training cutoff** of every pipeline model, so the models may remember the outcome. They are used to sanity-check the tier rules and the exposure map only, and are never reported as accuracy.
   - **Held-out test:** only events **after every pipeline model's stated training cutoff**. The cutoffs are recorded in config. Likely candidates:
     - Anthropic S-1 (26 Oct 2026) and S-1/A.
     - OpenAI's missed growth targets and its round cut to ~$20B (Oct 2026).
     - Anthropic compute deals, and OpenAI researcher departures to startups.
     - From BIT's own 6 Nov 2026 update ([../research/06_evals.md](../research/06_evals.md) §7):
       - the Oct 2026 AI-financing sell-off
       - Anthropic Q3 growth slowdown
       - Texas data-centre moratorium and SOXX −12% on 5 Nov
       - IREN–Anthropic prepaid contracts
       - Nscale's missed Microsoft delivery
     - **Headline comparison:** our first alert vs the date of BIT's own write-up.
   - **Recall probe:** each model is asked, with no context, about each held-out event. If it knows the outcome, the event moves to calibration.
5. **As-of replay over the last 90 days:** run the pipeline with no peeking at later data. Prompts that say "as of date X" do not stop the model from remembering, which is why the held-out set has to come after the cutoff. Measure:
   - recall of the held-out events
   - **lead time**: first ingest compared with the first GDELT/mainstream article
6. **Anonymisation ablation** (Glasserman & Lin): re-run triage and scoring on the gold set with lab, person and ticker names masked.
   - A large drop in scores means the model is relying on what it already knows about the entity, not on the text.
   - Cost: about $1–3.
7. **Proxy validation, not training:**
   - **PM event study** (MacKinlay):
     - Abnormal return of the tickers in the lab → ticker map (§4.1) against the benchmark for their market. That is SOXX/QQQ for US names, the benchmarks BIT's own fund updates use, plus Hang Seng Tech, STOXX 600 Tech or EWY/EWJ elsewhere. Measure over [0, +1] days, with a benchmark estimation window that does not overlap the event.
     - Use a **permutation test** against random non-event days for the same ticker; the t-test is unsafe with this few events.
     - Drop events within ±1 day of the ticker's earnings.
     - Questions: do high-scored events show larger |AR|? Does sign(AR) match the exposure map's sign?
   - **AI team:** adoption 2–4 weeks later (GitHub stars, HF downloads, OpenRouter token share) for items marked adopt/trial.
8. **Entity resolution:** pairwise F1 and B³ F1 on ~100 hand-checked people.
9. **Usefulness:** alerts per week per audience, the share a human would keep, seconds to verify an alert with its citation compared with without, and **$ per kept alert**. BIT says its AI bill has multiplied within months.
10. **Thesis review (BIT's own habit):**
    - Each PM alert states an expectation delta: consensus view → new evidence → affected holding.
    - For holdings above 5% NAV, it also carries the strongest counter-reading, mirroring their Devil's Advocate sessions.
    - The eval report includes a dated table: alert → stated implication → outcome at +5/+20 trading days, graded the way BIT grades its own theses.
10a. **Time-to-BIT (v0.4, the client-specific headline):** for 20 lab events with a known date of BIT's first public reaction ([../research/bit_deep/A_website.md](../research/bit_deep/A_website.md) §2.4), compare our first alert, as of the replay, with BIT's own output date.
    - **Examples:**
      - FT reported the OpenAI round cut on 30 Oct; BIT reacted on 6 Nov.
      - Bloomberg reported Anthropic's ~45% QoQ growth on 15 Oct; BIT reacted on 6 Nov.
      - Amodei published "Pace the Frontier" on 12 Sep; BIT reacted on 30 Sep.
    - **Report:** median lead in days, and how many events we caught at all.
    - **Caveat:** BIT's public date is an upper bound on when BIT knew internally.
10c. **Calibration of PM forecasts (v0.5):** every PM alert carries a frozen `forecast` (§4.9). At +5 and +20 trading days we grade it against abnormal return versus the §8.7 benchmark.
    - **Outcome label (v0.6.1, RC46, adapted from Trading-R1 with its look-ahead bugs fixed):**
      - The outcome is `S_h = AR_h / σ20,t`, where σ20 is trailing 20-day volatility computed from data up to t only, and the return is **strictly forward** (`shift(−h)`).
      - It falls into **fixed** buckets at ±0.5σ and ±1.5σ, never full-sample quantiles, giving strong−, −, neutral, +, strong+.
      - Direction is graded only when |S| ≥ 0.5. This replaces RC20's flat ±2% band, which would treat a 2% move in MSFT and in IREN the same.
    - **Report:** Brier score, a reliability diagram (5 bins), and hit rate with a bootstrap CI.
    - **PM-cost (v0.6.1, RC47, from Trading-R1's asymmetric reward):** a published 5×5 cost matrix in which confident wrong-direction calls cost more than misses. It is reported next to Brier and never tuned on the eval set.
    - **Reference forecasts:** p = 0.5 everywhere (no skill), and the base rate of positive AR for the ticker.
    - **Why:** every open-source finance agent we surveyed reports LLM-asserted, uncalibrated confidence. Prophet Arena and FutureX show Brier scoring on dated, resolvable claims is the accepted way to grade forecasts.
    - **Caveat:** with ~20–60 graded alerts the reliability diagram is coarse, and we say so.
10d. **Debate ablation (v0.5, P2, only if a counter-reading agent ships):** run the same alerts with and without the counter-reading step (§4.9). Compare precision@10, PM keep rate and $ per kept alert. TradingAgents, FinRobot, FinGenius and the other projects that use bull/bear debate publish no such ablation.
10b. **Position-change proxy (v0.4):** BIT's holdings can be rebuilt at quarter or half-year granularity ([../research/11_bit_capital_deep.md](../research/11_bit_capital_deep.md) §4).
    - **Sources:** 13F (CIK 0002053305; use the *filing* date, since filings for Q2 2020–Q4 2024 were all filed together on 2025-02-12), HANSAINVEST reports with shares bought and sold per period, and daily NAV.
    - **Question:** for about 25 AI names, did our lab signals in a period precede BIT's direction of change in the next snapshot?
    - **Held-out test:** the Q3 2026 13F (due 16 Nov 2026), which BIT's own Q3 quarterly suggests will show MSFT, NVDA and LITE re-adds.
    - **Framing:** a sanity check on relevance ("we flagged what moved BIT"), not alpha. It cannot give day-level timing or per-fund attribution.
    - **New job:** `bit_factsheet_snapshot`, daily, so the forward test has a real record.
11. **Explicitly not claimed:** IC, Sharpe, backtested P&L or time saved. About 20–60 material events over 90 days gives too few independent bets. A t > 3 bar (Harvey, Liu & Zhu) cannot be met. Funds expect this to be said plainly.

12. **Ground truth, backtest and proof:** full plan in [../research/06_evals.md](../research/06_evals.md) §8.
    - **Ground truth:**
      - EDGAR, lab pages and arXiv/GitHub/HF timestamps for *what happened and when*
      - GDELT first mention for *when the world knew*
      - Stooq prices for *market impact*
      - a **BIT-mentioned label set** extracted from BIT's 313 posts and ~90 podcast transcripts for *what the client cared about*
    - **Backtest:** an as-of replay over the window.
      - Every item carries `available_at`; changing pages are rebuilt from Wayback CDX snapshots.
      - A simulated daily clock runs the full pipeline.
      - The same replay runs the baselines (recency, engagement, keyword).
    - **Proof:** the §8.3 evidence ladder ends with a **forward test**.
      - Alerts are frozen in git daily for the final 2–4 weeks.
      - They are graded at +5 and +20 trading days.
      - The results go on a one-page scorecard (number, n, bootstrap CI, caveat).

13. **Judges and eval tooling (v0.6):**
    - **Rubric judge (RC38, idea from Dexter):**
      - Each gold insight and each digest has atomic `correct[]` and `contradiction[]` criteria.
      - Any contradiction scores 0; otherwise the score is the fraction of criteria met.
      - Samples are seeded and stratified by type and source.
      - The judge runs on the other model family and is logged to MLflow.
    - **Groundedness (RC39, from open_deep_research `tests/evaluators.py`):** the fraction of claims in a digest or deep dive that the judge marks as supported by the cited evidence. We report it alongside the code-checked RC11/RC12 strip and redaction rates.
    - **Blind mode (RC23, from ai-hedge-fund):** this implements §8.6.
      - Lab, person and ticker names are replaced with stable aliases.
      - Dates become relative offsets ("T−3d").
      - $ figures become percentiles within type.
      - Scores are compared with and without blinding.
    - **Run card (RC24, from Vibe-Trading):** each eval report states the eval window, each model's stated training cutoff and an **overlap flag**. Every metric cites the hash of its results file, and the A15 fingerprint is attached.
    - **Direction calibration (RC20, from daily_stock_analysis):**
      - Outcomes with |S_h| < 0.5 (the RC46 volatility-scaled neutral zone, §8.10c) count as neutral and are excluded from direction accuracy.
      - Any calibration factor is clamped to 0.5–1.5 and applied only after n ≥ 30 settled forecasts. Below that we report raw numbers only.
    - **Agent trajectory cases (RC40, P2, from ADK):** JSON cases giving the expected tool order for the deep-dive agent, run 5 times each.

These run in ather's `services/evals.py` as regression suites on every prompt change. The replay and forward test run as scheduled jobs on the P1 scheduler.

## 8a. Operations: the system we would be on call for (NEW in v0.3)

The spec's first criterion is "robust, reliable, monitored, alerting you when something breaks". v0.2 covered this with one watchdog line.

**SLOs**, shown on the Ops page; a breach notifies the `ops` audience:

| SLO | Target | Measured from |
|---|---|---|
| Source freshness | `now − last_success` ≤ 2 × expected cadence for every enabled source | `source_cursors`, connector profiles |
| Pipeline lag | Item fetched → insight scored, p95 ≤ 2 h (hourly sources) | `items.first_seen_at`, `insights.created_at` |
| Alert latency | Lab publishes (`available_at`) → alert, p50 ≤ 3 h | the same, plus `alerts` |
| Verify pass rate | ≥ 98% of extracted quotes are verbatim; a drop means prompt or model drift | `llm_calls.outcome` |
| Spend | Burn against the €100 total; warn at 50% and 80%; hard stop at the per-workflow cap | `llm_calls`, `budgets` |

**Failure modes and their handling:**

| Failure | Detection | Handling |
|---|---|---|
| Source down or rate-limited | Connector error class, 429/5xx | Backoff via token bucket; dead letter after N; watchdog if silent for 2× cadence |
| Page layout changed (crawl returns nothing or garbage) | Item count drops to 0 or extract yield collapses | Channel-rediscovery event → register agent (§4.1a); ops alert |
| LLM provider outage or 5xx | Gateway error rate | Fall back to the model in §6, which is a different provider via OpenRouter; queue and retry; never skip silently |
| Malformed structured output | Schema validation | One repair retry, then a dead letter with the raw response logged |
| Hallucinated quote or entity | Deterministic verify | Cross-family judge fixes or drops it; it is never shown; counted in the verify SLO |
| Duplicate alerts (webhook + poll, re-runs) | Idempotency key `(story, audience, rule)` | Coalesced per story; dedupe on the key |
| Prompt or model regression | CI eval gate on the gold set (quote rate, precision@10) | The change is blocked; the prompt version is pinned per run |
| Budget runaway (loop, backfill) | `budgets` check before each call | Degrade to the cheaper model, then hard stop, then ops alert |

**LLM gateway:**
- One wrapper owns every call: model routing, retries, caching, tracing and cost.
- It writes `llm_calls`: prompt version, model, tokens, $, latency, and whether the output parsed and verified.
- It traces to MLflow, which is already in the stack (P8).
- That makes the **cost per workflow** in §6 a measured query, not an estimate. The design doc reports measured numbers.
- **Response cache (v0.5, from ai-hedge-fund):** responses are keyed on `(role, model_id, prompt_version, sha256(rendered prompt))` and stored in `llm_cache`.
  - **Effect:** re-running an as-of replay, an ablation or a CI eval on unchanged inputs costs $0 and gives the same output. This matters on a €100 budget and fixes the non-reproducibility that the TradingAgents README admits to.
  - **Bypass:** set `cache=off` for the live pipeline when a sampled diversity run is wanted.
  - **v0.6 (RC41):** prompts carry no run date, run ID or timestamp. The as-of date is passed only as data inside the evidence. Without this, every replay would miss the cache.
- **Gateway hardening (v0.6):**
  - **Truncated replies (RC15, from Vibe-Trading):** `finish_reason=length` marks the output incomplete. Its tool calls are never run, and it goes to repair once and then to a dead letter. A stream with no finish reason is an error. Repeated finish chunks from OpenRouter are de-duplicated.
  - **Cost (RC42):** cost comes from OpenRouter's `usage.cost`. A token × price table, with cached tokens discounted, is the fallback (GPT-Researcher `costs.py`).
  - **Budget (RC43, from changedetection.io `LLMSettings`):** a global monthly ledger plus caps per workflow and per source. At a cap the action is `degrade` (cheaper model, or `skip_llm` for triage, which fails open as "notable"), not a silent stop. Every switch is logged and sent to ops.
  - **Intent-gate cache (RC7):** for page diffs, the cache key is `sha256(channel intent ‖ normalised diff)`, so an unchanged diff is never re-judged.
- **Run fingerprint (v0.5, from TraderHarness / FinSight):** every pipeline and eval run stores `sha256(source snapshot ids, prompt versions, model ids, config hash, register changelog head)`. Eval reports and the scorecard print it, so any number in the design doc can be traced to an exact, replayable run.

## 8b. Compliance and trust (NEW in v0.3)
- **GDPR (BIT is in Berlin, and we profile individuals):**
  - Lawful basis is legitimate interest (Art. 6(1)(f)); we write a short balancing note.
  - Only work-related, self-published public data is kept: papers, repos, professional posts and bios. No private life, no special-category data.
  - Raw person data is retained for 12 months.
  - `frontier purge <person>` removes a person's claims and identities and keeps a hashed tombstone, so they are not re-ingested.
- **Information barrier:** public sources only, so there is no path for MNPI. Each connector profile records its ToS constraints (X: post IDs only in the repo; EDGAR: a declared User-Agent).
- **Prompt injection (v0.5):** untrusted text is read only by tool-less, schema-constrained calls (§4.3). Agents with tools see verified records, not raw pages.
- **Audit:** `audit_log` records which alert was shown or exported to which user or audience, and when. Funds need this when a decision is reviewed.

## 9. Build order (backend first) and status
1. ✅ Platform: P1 Scheduler v2 + P2 job runtime + P7 Alembic and worker container (`4e254b7`).
2. ✅ Platform: P3 connector framework with about 20 sources (`20f5284`), P6 inbox (`f8d6358`), P8 MLflow experiments + prices (`7312b84`, `768ad94`).
3. **Next:** P9 LLM gateway + budget guard + ops SLOs (§8a). It is small, and everything after it depends on it for cost and traces.
   - **v0.6:** this step includes RC15 truncation handling, RC41 cache with date-free prompts, RC42 cost and RC43 degrade-not-stop. It also includes the RC1 as-of guard and swapping the EDGAR connector to edgartools (RC3), because every later step reads through them.
4. Frontier: register (labs, people, identities, exposure map, theses T1–T16) + 90-day backfill. Start the daily `bit_factsheet_snapshot` job now; it costs nothing, and the forward-test data starts building from today.
5. Frontier: triage → extract (with action block) → verify → score, writing `why_flagged` and `suppression_log`; gold labelling and evals.
   - **v0.6:** add RC7 intent gate, RC10 reader, RC14 abstain, RC11/RC12/RC13 gates on generated text, RC38 rubric judge, and H31 guardrail-bypass tests.
6. Routing, alerts with follow-ups, digests; feedback and rule trials.
   - **v0.6:** add the RC25 send ledger and timeline, RC26 "nothing material", RC30 morning-note skeleton, RC31 thesis pillars and RC19 settled decision log.
7. UI: Today, Insight, Register, Reports, Filtered, Ops (P0). Then Lab page, Run view and search (P1).
5a. Lab financials + compute-contract ledger (P0 since v0.4): they reuse the `financing` and `compute_deal` extraction, plus EDGAR.
8. Trend radar; frontier MCP server + webhook; analyst and deep-dive agents.
   - **v0.6:** the agents run on deepagents (RC32), the deep dive follows RC33 + RC34 + RC35, and the MCP server gets RC44 hardening.
9. Demo data pack (pg_dump + hydrate), README for clone to running in ≤3 commands, showcase report of the 3–5 best real insights, the design doc, the demo video.

**Cut-line and priorities:** see [FEATURES.md](FEATURES.md).

## 10. Decisions and open questions
- **Decided (2026-11-12): the register is agent-owned, not configured by hand** (§4.1, `frontier_register_agent`).
  - **How it works:** the agent bootstraps the register from a problem brief, then decides discovery, promotion, channels and identities through write tools. Those tools check evidence, handles, duplicates and caps in code.
  - **Humans:** they audit a weekly changelog and can revert any change. There is no approval queue.
  - **Replay:** backtests replay the append-only changelog and never re-run the agent.
  - **Trade-off:** we accept agent error, measured by audit precision and churn, in exchange for no manual configuration. We pay about $1/day for it.
- **Decided (2026-11-11): build on a branch inside ather.** The branch is `feature/frontier`, cut locally from `feature/rfq` at commit 962b4a2. That base includes auth, OpenRouter routing and the RFQ template; local `main` lacks them. `tmp/agent-data` and `.env` are git-ignored, so other users' conversations stay out of the repo. Before submitting, we still need to check: which repo or remote is shared with BIT (ather's origin is private), that seeded demo data replaces any personal data, and whether RFQ code and dependencies should be removed or kept as an optional extra.
- **Decided (2026-11-14): a clean public repo, not ather.** Option (a) below. Checked on `feature/frontier` (`768ad94`): the platform packages are nearly self-contained. `services/scheduler` (1.3k lines), `services/jobs` (0.5k), `services/connectors` (7.6k, 19 sources) and `services/notifications.py` (0.3k) import only `cruds.db` and `cruds.platform_models` from the rest of ather.
  - **Moves over:** those four, `cruds/db.py` + `cruds/platform_models.py`, `worker.py`, Alembic revisions 0002–0004 squashed into one initial migration, and the `frontend/src/components/platform` helpers.
  - **Written new in the repo:** the whole v3 harness in the HARNESS §7 package layout (gateway, workflow engine, evidence, knowledge graph, features, verify, insights, `agents_v2`, config, files, evals), the frontier pack, the UI in UI_DESIGN, compose profiles `core` and `full`. The agent runtime is built fresh on `langchain ≥ 1.5` + pinned `deepagents`, so the upgrade cannot break ather's chat.
  - **Stays in ather:** OTP/Google auth, channels, RFQ/CAD, wiki, credits. `services/ml` (MLflow) and the browser-service come over in the `full` profile. The new repo gets a minimal users / roles / audiences model for the policy layer.
  - **Direction of reuse:** ather stays the upstream for platform code; the v3 harness built here is ported back to ather afterwards.
  - **Not done yet:** the repo is not created and nothing is pushed.
  - (a) A clean public extraction: the `frontier` package plus only the platform pieces it uses (P1–P3, P6, P7).
  - (b) ather with RFQ/CAD moved into optional extras and an arm64 build.
  
  Decide this before starting P1, because it caps how much platform work is worth doing. The graders see only this repo.
- Deployment target for the "live link" (single VM with docker-compose, or a managed Postgres). The spec rates a live link above a repo, so this is worth a small VM even within budget.
- **Open (v0.3):**
  - ~~Should `theses.yaml` be seeded only from BIT's public theses?~~ **Decided (v0.4): public only**, T1–T16 (§4.9).
  - Should the PM noise budget (≤ 3 alerts/day) be confirmed in the on-site discussion? It sets the routing caps.
- X spend cap, and whether browser-use is allowed for X at all (ToS).
