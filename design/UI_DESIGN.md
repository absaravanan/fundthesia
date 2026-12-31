# Fund insights UI: design (draft v0.1, 2026-11-13)

**Review update (2026-11-15):** [REVIEW_V5.md](REVIEW_V5.md) records the gaps and changes. The [v5 execution contracts](ARCHITECTURE_V3.md#v5-execution-contracts-2026-11-15) govern recovery, time, budget, publication, config, evidence and evaluation where older text conflicts. Full v3 scope is preserved. Status claims below refer to upstream history unless verified in the target repo.

Companion to [HARNESS_ARCHITECTURE.md](HARNESS_ARCHITECTURE.md) (the harness), [TOOLS.md](TOOLS.md) (the agents' tool catalog) and [ARCHITECTURE.md](ARCHITECTURE.md) §4.6–4.9 (the frontier pack). This doc replaces the page list in ARCHITECTURE.md §4.6 with a full UI design: who uses it, what they do each day, the screens, the components, the data each screen needs, and the build order.

Mockups: a clickable Design canvas with six screens (Today, Insight detail, Bull vs bear, Book, Radar, System): https://claude.ai/artifact/N4yvwSdCzLWZRNG5mdh31x. It uses placeholder labs and tickers (Lab A, DCOP, CHIP1); none of it is real data.

---

## 1. Decisions in one table

| # | Decision | Why | Rejected |
|---|---|---|---|
| 1 | **The home page is a ranked feed of insights, not a dashboard of charts** | PMs and engineers act on events. A chart answers "how much", a feed answers "what do I do now" | KPI dashboard home; a chat-first home |
| 2 | **One app, one data set, an audience switch** (Investment / AI team) | The switch changes the lens, ranking, routing table and card format, not the data | Two apps; per-user custom feeds in v1 |
| 3 | **Every claim is one click from its source** | Trust is the product. If verifying a claim takes more than a minute, the PM won't use it | Summaries without inline citations |
| 4 | **"Why flagged" is the engine's own trace**, not an LLM explanation | The rules engine (§3.6.2 of the harness) records which rows fired. Showing that is honest and replayable | An LLM-written "why this matters" as the explanation |
| 5 | **Contested calls show both sides** (bull vs bear, cruxes, our lean) | The PM wants the argument, not a verdict. The cruxes tell them what to watch | Showing only the judge's verdict |
| 6 | **Noise you didn't see is visible** (Filtered page, with rescue) | It answers the reviewer's key question: did it keep the noise out? A rescue becomes a validation label | Hiding suppressed items |
| 7 | **Build in the clean `frontier-intel/ui` frontend, porting selected ather components** (React 19, Vite, Tailwind 4, Radix, TanStack Table, react-router 7, zustand) under a new `/intel` route group | Follows the confirmed clean-repo decision; port auth/chat/inbox/theme helpers with dependency and license checks | A separate Next.js app; Streamlit |
| 8 | **Dark-first, in BIT's house style**: near-black panels, mono uppercase labels, cyan / amber / mint accents. Light mode is supported | BIT's PMs already read their own site's widgets in this style (research/10). Familiar beats novel | A generic SaaS light theme |
| 9 | **Light on polish, heavy on states**: empty, stale, abstained, caveated, blocked, contested | The states are where trust is won or lost | Animations, custom charts beyond a few |
| 10 | **Desktop first; Today and Insight also work on a phone** | PMs read the morning note on the way in. Everything else is desk work | Full mobile parity |

---

## 2. Users and their daily loop

| User | Loop | What they need from the UI | Success looks like |
|---|---|---|---|
| **PM / analyst** (investment team) | 07:00 morning note on phone → alerts during the day → weekly thesis review → ad-hoc deep dive before a sizing decision | "What does this mean for our positions?" Tickers, direction, thesis pillars, what would make it wrong, what to watch | Reads the morning note in 3 minutes; verifies any claim in under a minute; acts on ≥1 item a week |
| **AI engineer** (AI team) | Weekly radar on Friday → alerts on open models, pricing and techniques → "how do I try it" | "What should we adopt or investigate?" Benchmarks, cost, licence, effort, a snippet or repo | Can go from alert to a running trial in 15 minutes |
| **Harness owner** (us) | Daily ops check → weekly scorecard and rule trials → register changelog review | Is it healthy, is it right, what did it drop, what did it cost | Catches a stale source the same day; every rule change has a trial behind it |
| **Risk / CIO** (occasional) | Book review, contested calls on large positions | Concentration, exposure moves, where the bull and bear disagree | Sees the strongest counter-case on every position above 5% NAV |

---

## 3. Information architecture

```mermaid
flowchart TB
  SW["Audience switch<br/>Investment / AI team"] --> T
  SW --> B
  SW --> R
  subgraph NAV["Primary navigation"]
    T["Today<br/>ranked alerts + notes"]
    B["Book<br/>positions and exposure (Investment)"]
    R["Radar<br/>models, techniques, pricing (AI team)"]
    TH["Theses<br/>pillars and scorecards"]
    L["Labs and people"]
    REP["Reports<br/>notes, reviews, memos"]
    ASK["Ask<br/>analyst chat"]
  end
  subgraph SYS["System (harness owner)"]
    REG["Register"]
    FIL["Filtered"]
    QUA["Quality<br/>scorecard, rules, trials"]
    RUN["Runs"]
    OPS["Ops"]
  end
  T --> INS["Insight detail"]
  B --> INS
  R --> INS
  TH --> INS
  L --> INS
  INS --> DEB["Bull vs bear panel"]
  INS --> EVD["Evidence drawer"]
  INS --> WAT["Watch conditions"]
  REP --> INS
  ASK --> INS
  FIL --> INS
```

**Navigation rules:**
- The audience switch sits in the top bar and is remembered per user. It changes which of **Book** or **Radar** is shown, the card format, and the routing table used for ranking.
- **Everything resolves to an Insight.** Feed cards, thesis updates, report bullets and chat citations all open the same Insight detail page, so there is one place to verify.
- **System pages** are visible to everyone (transparency), but grouped under a "System" menu so they don't compete with daily pages.
- Global search (`/` or ⌘K) covers insights, labs, people, tickers and theses.

**Routes** (new `/intel` group in `src/App.tsx`, lazy-loaded):

| Route | Screen |
|---|---|
| `/intel` | Today |
| `/intel/insight/:id` | Insight detail (`?ev=` opens the evidence drawer at an item) |
| `/intel/book`, `/intel/book/:ticker` | Book, position detail |
| `/intel/radar` | Radar (AI team) |
| `/intel/theses`, `/intel/theses/:id` | Theses, thesis detail |
| `/intel/labs/:id`, `/intel/people/:id` | Lab page, person page |
| `/intel/reports`, `/intel/reports/:id` | Report list, report reader |
| `/intel/ask`, `/intel/ask/:chatId` | Analyst chat (wraps the existing ather chat) |
| `/intel/watch` | Watch conditions |
| `/intel/system/register`, `.../filtered`, `.../quality`, `.../runs/:id`, `.../ops` | System pages |

---

## 4. Screens

Each screen lists its job, layout, key components, states, and the API it reads. The API names are in §6.

### 4.1 Today (home)

**Job:** in 3 minutes, know what's new that matters to me and what to do about it.

```
┌ top bar: logo · [Investment | AI team] · search ⌘K · inbox (3) · as-of 13 Nov 07:02 · avatar ┐
├ left rail (nav) ┬ main ──────────────────────────────────────────────┬ right rail ───────────┤
│ Today           │ MORNING NOTE · 13 Nov            [read full note →]│ WATCHING (4)          │
│ Book            │ Top call: one line + tickers + lean                │  crux → status        │
│ Theses          │                                                    │ CATALYSTS TODAY       │
│ Labs            │ FILTERS: tier ▾ type ▾ lab ▾ held only ☐  sort ▾   │  date · item          │
│ Reports         │ ┌ CRITICAL ─────────────────────────────────────┐  │ BOOK MOVES            │
│ Ask             │ │ one_sentence                         2h · NEW │  │  top 3 by exposure Δ  │
│ ─ System ▾      │ │ IREN ▲  AMZN ▲  · T3 financing quality ▲      │  │ DATA HEALTH           │
│                 │ │ CONTESTED  bull 0.62 / bear 0.41              │  │  ● all fresh          │
│                 │ │ why: row M-03 · 3 sources · lead 2d           │  │                       │
│                 │ │ [👍] [👎 reason ▾] [watch] [deep dive]        │  │                       │
│                 │ └───────────────────────────────────────────────┘  │                       │
│                 │ ┌ HIGH … ┐                                          │                       │
│                 │ "Nothing else material since 07:00" (sentinel)     │                       │
└─────────────────┴────────────────────────────────────────────────────┴───────────────────────┘
```

- **Insight card** (the core component, §5): tier stripe, one sentence, entity and ticker chips with direction, thesis-pillar chips, badges (`NEW`, `RISING`, `CONTESTED`, `CAVEATED`), a one-line "why" from the rule trace, source count, lead time, and actions.
- **The PM card** shows tickers, direction, thesis impact and a suggested step. **The AI-team card** shows the verdict (`ADOPT / TRIAL / IGNORE`), cost and benchmark deltas, licence and effort.
- **Grouped by tier**, then ordered by the fixed tie-break (corroboration, novelty, recency). The order is never re-sorted by an LLM.
- **Keyboard:** `j/k` move, `o` open, `+/-` feedback, `w` watch, `d` deep dive.
- **States:**
  - `NOTHING_MATERIAL`: a calm card ("Nothing material since 07:00; 214 items reviewed, 9 filtered as near-duplicates"), linked to Filtered.
  - **Stale data**: an amber banner naming the source and its last success, e.g. "X API last synced 9h ago; posts may be missing".
  - **Budget degrade**: a banner saying LLM steps are skipped and cards are rules-only.
- **API:** `GET /intel/feed?audience&since&tier&type&lab&held`, `GET /intel/notes/latest?audience`, `GET /intel/watch?status=open`, `GET /ops/health/summary`.

### 4.2 Insight detail

**Job:** decide whether to trust it and what to do, in under a minute.

```
┌ breadcrumb · tier badge · status (publishable | caveated) · as-of · score_version · [share] ┐
│ ONE SENTENCE (large)                                                                       │
│ entities · tickers ±  · thesis pillars ±  · time sensitivity                               │
├ left column (60%) ─────────────────────────────┬ right column (40%) ───────────────────────┤
│ WHAT HAPPENED  claims, each with [ev-1a2b] chips│ WHY FLAGGED (engine trace)                │
│ WHAT IT MEANS  audience take (PM or AI)        │  gates ✓ · row M-03 critical               │
│ FORECAST       ▲ IREN 20d · lean bull · p 0.62 │  "compute deal, filing, holding"          │
│                (uncalibrated until settled)    │  features: authority=filing, corrob=3,    │
│ FALSIFIER      what would prove it wrong       │  novelty=0.71, exposure=holding           │
│ BULL vs BEAR   (if run) → §4.3                 │  route: PM alert (row R-01)               │
│ EXPOSURE PATH  lab → mechanism → ticker (held?)│ STORY TIMELINE first seen · sources · lead │
│ DATA LIMITS / COVERAGE GAPS                    │ FOLLOW-UPS  open / confirmed / refuted     │
│                                                │ RELATED  same story, same thesis           │
├ action bar: 👍 · 👎 reason · watch crux · deep dive · add to DA agenda · mute (lab/type/person) ┤
└ evidence drawer (slides from right on any [ev-…] click): source, date, available_at, verbatim  ┘
   quote highlighted in context, link out, lineage (raw item → normalised → claim)
```

- **Citation chips** `[ev-1a2b]` open the **evidence drawer** with the verbatim quote highlighted in the stored source text. Quotes are exact matches (T2), so the highlight always lands.
- **Why flagged** renders the stored trace exactly: gates passed, the materiality row with its rationale, the feature values, the routing row. There is no regenerated text. It shows the `score_version` (rules-file hashes) so a replay shows why it was flagged *then*.
- **Status styles:**
  - *caveated*: amber outline, with the caveated fields marked;
  - *blocked forecast*: the event shows, and the forecast block reads "withheld: failed verification";
  - *abstained* extraction: a grey card saying what is missing.
- **Probabilities** always carry "uncalibrated" until that insight type has enough settled forecasts. After that, they show the reliability bucket, e.g. "calls like this were right 64% of the time (n=41)".
- **API:** `GET /intel/insights/:id` (includes `why_flagged`, `debate`, `followups`, `timeline`), `GET /intel/evidence/:ev_id`, `POST /intel/feedback`, `POST /intel/watch`, `POST /intel/deep-dive`.

### 4.3 Bull vs bear panel (inside Insight, and full-page from Reports)

**Job:** see the strongest case on each side, what they agree on, and what would settle it.

```
┌ BULL vs BEAR · judge: other model family · 2 rounds · $0.21 ────────────────────────────┐
│ OUR LEAN  ▲ bull · p 0.62 · contested (gap 0.21)                                        │
├ BULL CASE (mint, ▲) ─────────────────┬ BEAR CASE (coral, ▼) ───────────────────────────┤
│ 1 claim … [ev-…]  weight ●●●○         │ 1 claim … [ev-…]  weight ●●○○                   │
│   rebuttal from bear: conceded        │   rebuttal from bull: rebutted [ev-…]          │
│ 2 claim … struck (uncited)            │ 2 claim …                                      │
├ WHERE THEY DISAGREE (cruxes) ─────────────────────────────────────────────────────────── ┤
│ ◆ Q3 delivery of 50 MW at Childress on schedule?   [watch ✓] due 30 Nov                 │
│ ◆ Prepaid share above 20%?                          [watch]                              │
├ WHAT WOULD PROVE EACH SIDE WRONG ─────────────────────────────────────────────────────── ┤
│ bull wrong if … · bear wrong if …                                                        │
└ conceded points · struck arguments (collapsed) · run trace link ────────────────────────┘
```

- **Two columns, same structure**, so neither side looks favoured. Colour is never the only signal: each column also has an ▲ / ▼ icon and a label.
- **Struck arguments** stay visible but collapsed and greyed, with the reason ("uncited", "number off by 14%"). Hiding them would hide how the debate was cleaned.
- **Each crux has a "watch" toggle.** Watched cruxes appear in Today's right rail and fire an alert when evidence arrives.
- **Shadow mode:** while a product's debate runs in shadow mode, the panel is visible only to the harness owner and labelled "shadow: not shown to PMs".
- **API:** part of `GET /intel/insights/:id` (`debate`), `GET /intel/debates/:id` for the full record.

### 4.4 Book (Investment)

**Job:** see my positions through the lens of what the labs are doing.

- **Positions table** (TanStack Table): ticker, weight, day and 5-day move, **insight count (7d)** split by direction, thesis links, open follow-ups, and a **contested** flag where a bull vs bear review is open.
- **Exposure map view:** a small graph, lab → mechanism → ticker, for the selected position. It shows which private labs drive a public holding (for example Anthropic → compute contracts → IREN, AMZN).
- **Daily book review** (from the cron product): P&L attribution and exposure moves, all computed by code. The writer's text explains, and each number links to its feature.
- **Position detail** (`/intel/book/:ticker`): insight timeline, thesis pillars, open cruxes, settled forecasts on this ticker with outcomes.
- **States:** no positions loaded → a setup card pointing at the positions connector; a position with no insights in 30 days → "no lab signal" (that is information too).
- **API:** `GET /intel/book?as_of`, `GET /intel/book/:ticker`, `GET /intel/exposure/:ticker`, `GET /intel/reports?type=book_review&latest`.

### 4.5 Radar (AI team)

**Job:** know what to adopt or investigate this week.

- **Three lanes:** *Models* (open and closed releases with price and benchmark deltas against our current default), *Techniques* (orchestration, eval and training papers and repos), *Pricing and APIs* (price changes, new endpoints, deprecations).
- Each card carries a **verdict** (`ADOPT / TRIAL / IGNORE`), effort (S/M/L), licence, and **how to try it**: a model ID, a repo, or a three-line snippet with a copy button.
- **Adoption tracking:** a trial started from a card is logged, and the card later shows its 2–4-week adoption proxy (stars, downloads, OpenRouter share).
- **Theme radar** strip: themes rising across at least 2 labs (z ≥ 2 over the 12-week baseline), e.g. "KV-cache compression from 3 labs in 4 weeks".
- **API:** `GET /intel/feed?audience=ai&lane=…`, `GET /intel/trends`.

### 4.6 Theses

**Job:** see which of our theses the evidence is strengthening or weakening.

- **Thesis list:** each thesis with conviction (H/M/L), a 4-week and 12-week pillar scorecard (▲ strengthened / ▼ weakened / – neutral counts), and the date of the last weakening.
- **Thesis detail:** pillars with their insight streams, **disconfirming evidence first**, invalidating risks, the dated update log (written by code from verified insights), the weekly review document, and bull vs bear reviews for each weakened pillar.
- **API:** `GET /intel/theses`, `GET /intel/theses/:id`.

### 4.7 Labs and people

- **Lab page:** a 12-week timeline by insight type, the **KPI tracker** (run-rate, funding, contracted compute, open roles, price per Mtok, release cadence). Each point is marked `reported` or `estimate`, with its source. Also: top contributors (by tier), people moves, the compute-contract ledger, and the tickers the lab maps to.
- **Person page:** identities (X, arXiv, GitHub, HF) with resolution confidence and evidence, tier and the rule that made them "key", output in the window, moves, and their insights.
- **Chart rule:** one line chart pattern only (the existing `components/platform/LineChart.tsx`). Reported points are solid, estimates hollow, and an outcome marker shows where an estimate was later confirmed.
- **API:** `GET /intel/labs/:id`, `GET /intel/labs/:id/kpis`, `GET /intel/people/:id`.

### 4.8 Reports

- **List:** morning notes, weekly digests (PM Monday, AI Friday), book reviews, thesis reviews and deep-dive memos, filterable by type, audience and date.
- **Reader:** BIT house style for PM notes (numbered footnotes with source and date, a 2–4 key-figure header). Every bullet links to its insight. A **"what we got wrong"** section lists settled misses.
- **Deep-dive memo:** sections from the analysts, the bull vs bear panel, the grader's verdict, and a link to the run.
- Export to PDF and Markdown. German rendering is optional for PM notes.
- **API:** `GET /intel/reports`, `GET /intel/reports/:id`.

### 4.9 Ask (analyst chat)

- **Wraps the existing ather chat** (`components/chat/*`) with an intel agent profile. Answers cite `ev-` IDs, rendered as the same citation chips, which open the same evidence drawer.
- **Tool steps are visible.** Each call shows its dotted name from [TOOLS.md](TOOLS.md) (`data.filings.8k_items`, `kg.exposure_path`, `compute.abnormal_return`), its arguments, time and row count, and the `ev-` ID it produced. Action tools (`action.create_watch`, `action.request_deep_dive`) show a confirm card before they run.
- **Starters:** "What changed at Anthropic this week that touches AMZN?", "Argue both sides on IREN", "What should we trial from this week's open models?"
- A question about a fuzzy condition ("tell me when…") creates a **watch condition** after confirmation.
- Clarifying questions use the existing interrupt UI.

### 4.10 Watch conditions

- A list of watched cruxes, follow-ups and user rules, each with its status: `open`, `confirmed`, `refuted` or `expired`. Each shows the matching evidence when it resolved and the due date.
- Created from: a crux toggle, an alert's follow-up, chat, or a manual rule.

### 4.11 System pages (harness owner)

| Page | Job | Contents |
|---|---|---|
| **Register** | Trust who and what is tracked | Labs and people, identity confidence, coverage per lab (below 70% marks a blind spot), the register agent's weekly changelog with rationale and one-click revert, candidate inbox |
| **Filtered** | Prove the noise gate works | Suppressed stories by stage (gate, near-duplicate, cap, coalesced, muted), the ZEN row that fired, **Rescue** (becomes a validation label) |
| **Quality** | Know whether it is right | **Scorecard:** precision@10 vs baselines, tier vs proxy correlation, Brier and reliability per insight type, bull / bear / judge Brier, debate lift. **Rules:** ZEN tables rendered read-only with row rationales and hit counts, and the sensitivity result (Kendall τ). **Trials:** the ledger with code verdicts |
| **Runs** | Watch or replay an agent run | BIT's "AI Agent" layout: sources with latency, plan and tool-call trace (dotted tool name, ms, rows, `ev-` ID; TOOLS.md §5), artefacts with a verdict badge. Replays take an as-of date |
| **Ops** | Know it's healthy | Source freshness, connector lag, dead-letter depth, budget burn by scope, cache hit rate, abstention and verifier-drop rates; links into existing admin pages (schedules, connectors) |

---

## 5. Component library

Built on the existing `components/ui` primitives (badge, button, card, select) and Radix. New components live in `src/components/intel/`.

| Component | Used in | Notes |
|---|---|---|
| `InsightCard` | Today, Book, Radar, Theses, Labs | Variants `pm` / `ai` / `compact`. Props come straight from the `Insight` schema. Tier stripe on the left edge |
| `TierBadge` | everywhere | critical / high / medium / low; the text label is always shown, never colour alone |
| `TickerChip` | cards, detail | Ticker + ▲/▼ + held dot; hover shows weight and day move |
| `PillarChip` | cards, theses | Thesis id + pillar + ▲/▼/– |
| `CitationChip` + `EvidenceDrawer` | detail, reports, chat | One drawer for the whole app; deep-linkable with `?ev=` |
| `WhyFlagged` | detail, filtered | Renders the stored engine trace; shows `score_version` |
| `DebatePanel` | detail, reports | Two symmetric columns, cruxes, falsifiers, struck arguments collapsed |
| `CruxRow` | debate, watch, Today rail | Crux text, watch toggle, status, due date |
| `ForecastBlock` | detail | Direction, target, horizon, lean or p, "uncalibrated" tag until enough settled |
| `StatusBanner` | top of pages | stale / budget degrade / shadow mode / replay as-of |
| `NothingMaterial` | Today, reports | The sentinel state, with counts and a link to Filtered |
| `ExposurePath` | detail, book | lab → mechanism → ticker, as inline steps (small graph on Book) |
| `RuleTable` | Quality | Read-only ZEN decision table with rationale and hit counts |
| `RunTrace` | Runs | Reuses ather's AgentSteps / ToolSteps |
| `FeedbackBar` | cards, detail | 👍, 👎 with reason codes, mute menu |

---

## 6. Data contracts

All endpoints are read-mostly REST on the existing FastAPI app under `/api/intel`. They return the stored records the harness already writes, so the UI computes nothing that matters.

| Endpoint | Returns | Source tables |
|---|---|---|
| `GET /feed?audience&since&tier&type&lab&held&lane&cursor` | `InsightCard[]` (projection of `Insight` + why-flagged summary) | `insights`, `why_flagged`, `story_timeline` |
| `GET /insights/:id` | Full `Insight` + `why_flagged` trace + `debate` + `followups` + `timeline` + related | + `debates`, `followups` |
| `GET /evidence/:ev_id` | Source, dates (`published_at`, `available_at`), verbatim quote with offsets, context, lineage | `evidence`, `raw_items` |
| `GET /notes/latest?audience`, `GET /reports`, `GET /reports/:id` | Report records with insight links | `reports` |
| `GET /book?as_of`, `GET /book/:ticker`, `GET /exposure/:ticker` | Positions, attribution, exposure graph | `positions`, `features`, `exposure_edges` |
| `GET /theses`, `GET /theses/:id` | Theses, pillars, scorecards, update log | `theses`, `insight_theses` |
| `GET /labs/:id`, `/labs/:id/kpis`, `/people/:id` | Entity pages | KG tables, `lab_kpis`, `lab_compute_contracts` |
| `GET /trends` | Theme radar items | `insights(type=trend)` |
| `GET /watch`, `POST /watch`, `PATCH /watch/:id` | Watch conditions | `watch_conditions`, `followups` |
| `POST /feedback` | `{insight_id, audience, vote, reason}` | `feedback` |
| `POST /deep-dive` | Starts a run; returns `run_id` (SSE progress via the existing stream) | runs |
| `GET /system/filtered`, `/system/quality`, `/system/rules`, `/system/trials`, `/system/ops` | System page data | `suppression_log`, scorecards, rules files, `trials`, ops views |

- **Live updates:** new alerts arrive over the existing SSE stream (`@microsoft/fetch-event-source`) and appear at the top of Today with a "2 new" pill, never by reshuffling the list under the reader.
- **As-of mode:** any read endpoint accepts `as_of`. The UI shows a purple "Replay as of …" banner, and all pages render what was known then. This is the as-of eval made visible.

---

## 7. Visual system

| Token | Dark (default) | Light | Use |
|---|---|---|---|
| `--bg` / `--panel` | `#0B0E12` / `#12161C` | `#F6F7F9` / `#FFFFFF` | Page / panels with 1px borders |
| `--line` | `#232A33` | `#DDE2E8` | Borders, dividers |
| `--fg` / `--muted` | `#E6EAF0` / `#8A96A6` | `#141A22` / `#56606E` | Text |
| `--invest` | cyan `#04E2FF` | `#0077A8` | Investment lens, links |
| `--ai` | amber `#E8B86A` | `#9A6700` | AI-team lens |
| `--agent` | mint `#7DFFC4` | `#1D7A4A` | Agents, system, bull ▲ |
| `--bear` | coral `#FF8A7A` | `#B3362C` | Bear ▼, consensus line |
| `--tier-critical/high/medium/low` | coral / amber / cyan / grey | darker equivalents | Tier stripe and badge (always with text) |

- **Type:** Inter for body (15px), JetBrains Mono uppercase (11–12px, 0.08em tracking) for labels, IDs, tickers and numbers, tabular figures for all numbers.
- **Density:** 8px grid; cards 16px padding; feed width ~760px so lines stay readable.
- **Accessibility:** WCAG AA contrast in both themes; direction and tier never conveyed by colour alone (▲/▼ icons and text labels); full keyboard navigation; focus rings visible; the evidence drawer traps focus and closes on Esc.
- **Theme:** uses the existing `themeStore`; dark is the default for `/intel`.

---

## 8. Build order

| Phase | Ships | Depends on (harness phase) |
|---|---|---|
| **U1** | `/intel` route group, top bar with audience switch, Today feed with `InsightCard`, Insight detail with `WhyFlagged` and `EvidenceDrawer`, feedback | H2 (evidence, Insight schema), ZEN rules trace |
| **U2** | Reports list and reader, morning note on Today, Filtered with rescue, Register | H2, H5 notes |
| **U3** | Book and position detail, Theses, Labs and People, KPI charts | H3 (KG, features) |
| **U4** | `DebatePanel`, cruxes and Watch, Ask (chat wrapper with citation chips), deep-dive launch | H4–H5 (agents, bull vs bear) |
| **U5** | Quality (scorecard, rules, trials), Runs, Ops, as-of replay mode | H6 (eval lab) |

Each phase ships with component tests (vitest) on the states in §4, using fixtures recorded from the API, not live data.

---

## 9. Open questions

| # | Question | Current answer |
|---|---|---|
| 1 | Where do positions come from? | A positions connector (CSV or file drop first); the Book page shows a setup card until it exists |
| 2 | Per-user feeds beyond the audience switch? | Not in v1. Mutes and watches give enough personalisation; revisit after feedback |
| 3 | Show probabilities to PMs before calibration? | Show the lean and label any p "uncalibrated"; switch to reliability buckets per type once settled forecasts allow |
| 4 | Email and Slack rendering | The same `InsightCard` projection rendered server-side (Apprise); links deep-link into Insight detail |

Mockups (placeholder data): https://claude.ai/artifact/N4yvwSdCzLWZRNG5mdh31x
