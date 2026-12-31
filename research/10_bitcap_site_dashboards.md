# BIT Capital website — dashboard diagrams and how they are built

Captured 2026-11-12 from https://bitcap.com/en/investmentansatz (desktop 1440×900, 2× DPR). Screenshots are in [`bitcap_site/`](bitcap_site/). To recapture, run `node bitcap_site/capture.js <out_dir>` (Playwright).

All dashboard diagrams live on the **Investment Approach** page. The homepage, team, careers, products, news and podcast pages have none (checked for `bitviz-*` markup). The page carries this disclaimer (German, paraphrased): *all visualisations are illustrative, based on real use cases and processes, but show no real data, research results or forecasts.*

## How the site is built

| Layer | What they use |
|---|---|
| CMS / hosting | **Webflow** (assets on `cdn.prod.website-files.com`), jQuery 3.5 + webflow.js |
| Motion | **GSAP 3.15** + ScrollTrigger + SplitText (text reveal with a blinking caret) |
| Custom JS | Small scripts on **Netlify** (`bitcapital.netlify.app/*.js`): `hero-pattern`, `sticky-nav`, `nav-scroll`, `claims-animation`, `text-reveal`, `anevis-lazy` (fund data widget), `hubspot-forms`, `video-events` |
| Dashboards | Each one is a **self-contained Webflow embed** (`.w-embed`): one `<style>` + an inline vanilla-JS IIFE that builds **SVG/DOM** from a hard-coded `DATA` object. No chart library (no D3 or Chart.js). CSS classes are namespaced per widget (`bvae-`, `bvkp-`, `bvaa-`, `bv-`). They start on `IntersectionObserver` and pause off-screen. |
| Other | Bunny.net video (`playerjs`), Cookiebot, GTM/GA4, HubSpot forms |

**Visual language of the dashboards:** near-black panels, a monospaced uppercase label font, and a few accent colours: cyan `#04E2FF` (primary/BIT), amber `#E8B86A` (alternative/AI), mint `#7DFFC4` (internal/agents) and coral (consensus). Tab cards look like `01 Data / INPUT  80 TB`, with thin 1px borders and a glow on the active tab.

---

## 1. Human x AI Investment Platform ("alpha engine", `bvae-`)
![Human x AI platform](bitcap_site/01_human_x_ai_platform.png)

- An SVG orbit diagram with three pillars:
  - **Stock-picking** (steps 1–4): ideation → leaders selection → fundamental research → network intelligence.
  - **Human ∩ Tech = "Co-Intelligence"**: tech feeds *Forecasts & Scores* and *Signals & Alerts* up to the human, who holds *Decision Authority*.
  - **Highly Active Management** (steps 5–8): risk framework → high-conviction weightings → valuation discipline → portfolio rotation.
- Clicking any node opens a tooltip with a progress bar. Example copy: "TECH delivers forecasts, scores and signals… hundreds of millions of tokens from structured and unstructured data sources."

## 2. KPI-Forecasts (`bvkp-`)
| Company A — Revenue (Mio $) | Company B — Advertising revenue (%) | Company C — DAU (%) |
|---|---|---|
| ![](bitcap_site/02_kpi_forecast_company_a.png) | ![](bitcap_site/02_kpi_forecast_company_b.png) | ![](bitcap_site/02_kpi_forecast_company_c.png) |

- Three company tabs (Health-Tech / Advertising / Edu-Tech), each with one KPI pill.
- An SVG line chart with **three series**:
  - **BIT Capital Forecast** (cyan)
  - **Actual Reported** (white)
  - **Consensus** (coral)
- The chart runs 2018 → 2026, and the shaded region at the right edge is the next quarter's forecast.
- Hovering shows a cursor; a bottom strip shows *Quarter · BIT forecast · Consensus · Reported* for the hovered point.
- The message: **our model tracks the reported number more closely than consensus does.**

## 3. AI Agent (`bvaa-`) — the closest match to an "agent run" UI
| Earnings Analysis | Competitive Memo | DCF Model |
|---|---|---|
| ![](bitcap_site/03_ai_agent_earnings_analysis.png) | ![](bitcap_site/03_ai_agent_competitive_memo.png) | ![](bitcap_site/03_ai_agent_dcf_model.png) |

The panel has three columns, plus a typed prompt bar above them:
1. **Data sources** with latency:
   - Internal: Research Vault, KPI Database, Earnings Transcripts, Analyst Notes, Watchlist & Theses, Portfolio History, Meeting Notes.
   - External: Bloomberg Feed, R-Analytics Tick, News & Filings Stream.
   - Models: DCF, WACC, MC-Sim.
2. **Reasoning + tools (trace)**: a 5-step *Plan* checklist, then *Tool calls* with args, ms and row count (e.g. `vault.fetch_filings(ticker=A, period=Q3) 240ms · 14`, `market.consensus`, `model.surprise_calc`, `memo.draft_q3`).
3. **Generated documents**: file cards (PDF/XLSX) with 3 *Key results* each, plus a header **verdict badge**.

| Scenario | Prompt | Verdict badge | Outputs |
|---|---|---|---|
| Earnings | "Analyse Company A Q3 earnings vs. consensus…" | `BEAT · +6.4% EPS` | Analysis memo PDF, earnings forecast XLSX |
| Competitive | "Compare Company B against its three closest peers…" | `HOLD · Rank 2 / 4` | Peer memo PDF, signal scan XLSX (73 signals) |
| DCF | "Build a DCF model for Company C." | `UPSIDE +14% · FV € 87.40` | DCF XLSX (Monte Carlo, 10k paths), sensitivity memo PDF |

This mirrors the job post's "Aion" agentic research platform: tools are namespaced by source (`vault.*` internal, `market.*` / `external.*` feeds, `model.*` quant, `memo.*` writer).

## 4. Data-Machine (`bv-`)
| 01 Data / Input — 80 TB | 02 Models / Process — 21 | 03 Outputs / Delivery — 18+ |
|---|---|---|
| ![](bitcap_site/04_data_machine_data_input.png) | ![](bitcap_site/04_data_machine_models_process.png) | ![](bitcap_site/04_data_machine_outputs_delivery.png) |

- An animated SVG flow (`<animateMotion>` particles, about 270 paths) that runs **Ingest → Model layer → Deliver**.
- Each tab highlights one stage, and a legend strip below lists its categories with counts:

| Stage | Categories (count) |
|---|---|
| Data (80 entries) | Market Data 18 (L2, options) · Fundamental 12 (filings, KPI, consensus) · Alternative 29 (web, credit, satellite) · BIT Internal 21 (vault, notes, watchlist) |
| Models (21) | Statistical 7 · Machine Learning 3 · AI / Deep Learning 6 · **Agentic Processes 5** |
| Outputs (26) | Research & Memos 4 · **Signals & Alerts 11** · Models & Valuations 3 · Portfolio Management 8 |

### What "Models" means here
The website shows two different things called "models":
1. **Data-Machine → 02 Models / Process (21):**
   - This is BIT's whole analytics layer, between raw data and outputs.
   - It has four categories: Statistical 7, Machine Learning 3, AI / Deep Learning 6, Agentic Processes 5.
   - **The names are not public.** In the widget script every category has `items: []` and only a hard-coded `count`, so the chip grid stays empty.
   - From BIT's other pages, the likely members are:
     - **Statistical:** "BIT Forecast" KPI models that predict quarterly results (the KPI-Forecasts widget) and the proprietary 5-factor risk model.
     - **ML:** signal and scoring models on alternative data. Over 75% of trades are influenced by systematic signals.
     - **AI / Deep Learning:** LLM pipelines (500M+ tokens a month, 30+ AI processes).
     - **Agentic:** the research agent shown in the AI Agent widget (earnings analysis, competitive memo, DCF). This is "Aion" in the job post.
   - The mapping is inference `[?]`.
2. **AI Agent → Data sources → Models (DCF, WACC, MC-Sim):**
   - These are quant tools the agent calls, like functions: discounted cash flow, cost of capital, and a Monte Carlo simulation.
   - In the trace they appear as `model.wacc`, `model.dcf_montecarlo`, `model.surprise_calc` and similar.
   - They are deterministic calculators the LLM calls. The LLM does not do the arithmetic, which is the same "LLM reads, code computes" split our architecture uses.

**For our system:** the frontier pipeline would sit in their *Models* layer as one more **Agentic Process**. It feeds their *Signals & Alerts* output category (11 entries today).

## 5. Risk Management cards
![Risk management](bitcap_site/05_risk_management_cards.png)

Three hover cards, each with a 3-segment donut that highlights its own segment. Hovering a card shows its text:

| Card | Content |
|---|---|
| **Bottom-up timing & sizing** | Daily KPI monitoring with alternative data, plus Devil's Advocate sessions for positions above 5% NAV |
| **Top-down** | Macro, liquidity and factor management: macro team led by Marcel Oldenkott, a proprietary 5-factor risk model, restrictive hedging |
| **Governance** | An independent Risk Committee (CCO + ops) reviewing monthly VaR and liquidity stress, plus ad-hoc meetings |

---

## Takeaways for the Frontier Lab Intelligence UI
- **Reuse the AI Agent layout** for a frontier run view:
  - Left: sources such as arXiv, GitHub, HF and X, with latency and freshness.
  - Middle: plan + tool-call trace with ms and rows (our run store already records this).
  - Right: generated artefacts (digest PDF, alert list), each with three key results and a **verdict badge** (e.g. `ACCELERATING · +2 labs`, `ALERT · Anthropic compute deal`).
- **Use the KPI-Forecast chart pattern** for lab or researcher scores over time:
  - Our signal vs. a "consensus" baseline (press or market narrative) vs. the realised outcome (release, funding, hire).
  - That is the as-of eval story, told visually.
- **Data-Machine framing:** describe our pipeline as Ingest (connectors) → Process (deterministic scoring + agents) → Deliver (alerts and digests per audience). Their *Signals & Alerts* output category is exactly where this product slots in.
- **Match the house style:** dark panels, mono uppercase labels, cyan/amber/mint accents, tabs with a big number. Keep it data-light and illustrative, as theirs is.
