# Connector and source gaps (2026-11-12)

Checked against: `design/ARCHITECTURE.md` §4.1–4.2 and §8, and the connector code in `ather/backend/services/connectors/` on branch `feature/frontier`.

## Build status (2026-11-12, later the same day)
Built in ather `feature/frontier`, commit 20f5284 (not pushed). 85 offline connector tests pass.

| Item | Status | Where |
|---|---|---|
| B3 PDF extraction | Done. pdfminer.six (already installed via markitdown). `crawl` follows linked PDFs from any host; `page_diff` diffs re-issued PDFs. | `services/connectors/pdf.py`, `crawl.py`, `page_diff.py` |
| B4 CSV mode | Done. Rows keyed by a column, optional column whitelist. | `page_diff.py` |
| B1 GitHub profiles | Done. Identity item first, then `profile_change` on company / orgs / bio / links. | `github.py` stream `profiles` |
| B2 GitHub contributors | Done. `/stats/contributors` once per repo per day; 202 is retried next run. | `github.py` stream `contributors` |
| A1 Semantic Scholar | Done. Streams `authors`, `papers` and `author_search` (candidates for review). | `sources/scholar.py` |
| A2 Prices | Done. Stooq **now needs a free key from a CAPTCHA form**, so Yahoo chart (no key, unofficial) is the fallback. Two more free providers were added in commit 768ad94. **Tiingo** is an official free token for US stocks and ETFs (~50 req/h, 1,000/day). **Massive Basic** is a free key: 5 req/min, US only, 2 years of history, set with `massive_plan: free`, the default. `massive_plan: paid` uses the budget cap. Suggested order for the eval: `stooq, tiingo, yahoo, massive`. Non-US tickers and indices (`.KS`, `.HK`, `.T`, `^HSTECH`) still rely on Stooq or Yahoo. | `sources/prices.py` |
| Paid: OpenAlex, Crunchbase, NewsAPI | Done. All are **off by default** (`monthly_request_cap: 0`); they need a key and a cap. Crunchbase field ids are marked `[verify]` against the licence. | `sources/{openalex,crunchbase,newsapi}.py`, `budget.py` |
| B5 Form D, C config entries, A3 OpenReview | Not built. B5 and C are config-only and go into `frontier/config/sources/*.yaml` with the domain package. | — |

## Where we stand
Fifteen connector types are built: `rss`, `arxiv`, `github`, `edgar`, `huggingface`, `x`, `gdelt`, `bluesky`, `youtube`, `crawl`, `page_diff`, `job_board`, `postgres`, `sql` and `mcp`. Together they cover most of the §4.2 ingest table.

The remaining gaps are in **register / entity resolution**, **evaluation** and **model and system cards**, not in bulk ingestion.

## A. New connector types (code needed)

| # | Connector | Why it's required | Access | Priority |
|---|---|---|---|---|
| A1 | **`scholar` (Semantic Scholar)**. Streams: `authors` (authorId, aliases, affiliations, h-index, paper list) and `papers` (citations, influential citations). | Step 2 of identity resolution in §4.1. Needed to rank the "layer below" by recent output, and for the affiliation-change (talent-move) signal. arXiv affiliations are sparse. | Free API key, introductory limit of **1 RPS on all endpoints**. Unauthenticated limits are disputed, so use a key. Batch endpoints: `/author/batch`, `/paper/batch`. | **Must** |
| A2 | **`prices` (Stooq CSV; yfinance as fallback)**. Daily OHLC for tickers in the exposure map. | The eval in §8 measures implication → outcome at +5/+20 trading days. It needs prices, plus a benchmark (SOXX/QQQ) for abnormal returns. | Stooq is free CSV with no key. yfinance is unofficial and breaks, so it is fallback only. Mark the eval as "eval only". | **Must** (eval) |
| A3 | `openreview` (optional). | Proxy ground truth: did a paper we flagged get accepted, or score well? ICLR 2027 submissions are anonymous until decisions, so this does **not** help with author attribution in our window. | Free; `openreview-py` v2 client. Rate limits are undocumented, so cache aggressively. | Should |
| A4 | `openalex` (optional). | Fallback for institution IDs when S2 lacks an affiliation. | **Paid beyond the free tier now.** API keys have been mandatory since Feb 2026. A free key gives **$1/day** of usage (no key: $0.10/day). | Skip unless S2 gaps show up |

## B. Missing streams on existing connectors (code needed)

| # | Connector | Gap | Why | Priority |
|---|---|---|---|---|
| B1 | `github` | A **`users` profile stream**: `twitter_username`, `blog`, `company`, `bio`, public org memberships. Snapshot-diffed. | Step 1 of identity resolution (links people declare themselves). A changed `company` or org is a talent-move signal. Today `users` is only an owner list for repos. | **Must** |
| B2 | `github` | **`contributors` per tracked lab repo** (top committers over the last 12 months). | Input (c) of the "key person" rule in §4.1: top committers to lab orgs. | **Must** |
| B3 | `crawl` / `page_diff` | **PDF extraction** (pymupdf/pypdf). No PDF handling exists today. | System and model cards (Anthropic, OpenAI, DeepMind) are PDFs, and the spec names them as a primary lab channel. Card contributor lists also feed input (b) of the key-person rule. | **Must** |
| B4 | `page_diff` | **CSV mode** keyed by a column. | Epoch AI's frontier/notable models CSV (see C below). Diffing it as text works, but gives poor items. | Should |
| B5 | `edgar` | No code change. Add **Form D** to `form_types` and run full-text search on stealth-lab names. | Private spinouts (SSI, Thinking Machines, Reflection, etc.) file Form D when they raise. It's the only free primary source for their financing. `[verify which have filed]` | Should |

## C. New sources: config only, no new code

| Source | Connector | Use |
|---|---|---|
| Researcher blogs / Substacks: Lilian Weng, Karpathy, transformer-circuits.pub, Interconnects, others per register | `rss` / `crawl` | The "layer below" publishes here, not on X. Cheap compared with X. |
| Podcasts and talks: Dwarkesh, Latent Space, NeurIPS / CS25 / lab YouTube channels | `youtube` (+ transcripts), `rss` | The spec's "conference talks" channel. |
| Google News RSS per lab | `rss` | Corroboration, plus a second timestamp for first mainstream coverage next to GDELT (lead-time metric). |
| Model and deprecation docs (Anthropic models overview, OpenAI deprecations, Gemini model list) | `page_diff` text | Release and retirement signals for the AI team. |
| OpenRouter `/api/v1/models` (already planned), plus the OpenRouter rankings page and the LMArena leaderboard | `page_diff` json/text | Usage share and adoption of open vs closed models. Feeds AI-team "adopt/trial" calls and PM "who's winning inference". |
| Epoch AI **frontier / notable models CSV** (CC-BY, updated daily) | `page_diff` (B4) | Training compute per model. Enriches capability insights and serves as proxy ground truth for "was this a frontier release". |
| Lab safety and policy hubs (Anthropic RSP / transparency, OpenAI Preparedness, DeepMind FSF) | `crawl` | The `safety_event` insight type; BIT's Q3 thesis on demand for safety and security. |
| Status pages (status.anthropic.com, status.openai.com; Statuspage RSS) | `rss` | Optional: incident frequency as a capacity-strain proxy. Low priority. |
| More EDGAR filers: NVDA, AVGO, MU, TSM (6-K), CRWV, NBIS, IREN, ORCL, MSFT, AMZN, GOOGL | `edgar` | Partner filings that name labs (compute deals). |

## D. Deliberately not added (state this in the design doc)
- **LinkedIn**: no usable API and ToS-hostile. Talent moves come from X bio diffs, GitHub `company`, S2/arXiv affiliations, and GDELT/news instead.
- **Crunchbase / PitchBook / Dealroom**: paid. Use Form D, the S-1 and news instead.
- **X via browser-use or Nitter**: ToS risk and unreliable. Keep the paid API with a capped handle list.
- **Papers with Code**: shut down. HF Daily Papers replaces it.
- **OpenAlex as a primary source**: no longer free at volume (A4).

## E. MCP servers still to seed (P4, agent drill-down only)
GitHub (official, `/readonly`), Hugging Face (`hf.co/mcp`) and Playwright. A Semantic Scholar MCP is optional for the analyst agent; A1 is the cheaper bulk path.

## Suggested order
B3 (PDF cards), then B1 + B2 (GitHub identity and committers), then A1 (S2), then C config entries, then A2 (prices, before the eval), then B4 / B5, then A3.
Everything except A2's yfinance fallback is free. Budget impact is ~€0. X remains the only paid source.

## Sources
- [Semantic Scholar API overview](https://semanticscholar.org/product/api) · [S2 tutorial](https://webflow.semanticscholar.org/product/api/tutorial)
- [OpenAlex authentication and pricing](https://developers.openalex.org/api-reference/authentication) · [OpenAlex keys required (Feb 2026)](https://groups.google.com/g/openalex-users/c/rI1GIAySpVQ)
- [Epoch AI models data](https://epoch.ai/data/ai-models) · [Epoch downloads](https://epoch.ai/data/ai-models-documentation/downloads)
- [openreview-py docs](https://openreview-py.readthedocs.io/en/latest/api.html)
