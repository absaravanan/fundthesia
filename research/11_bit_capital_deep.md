# BIT Capital: deep research synthesis (2026-11-12)

This goes beyond [01_bit_capital.md](01_bit_capital.md). It draws on four research tracks, whose notes carry a URL for every fact:
- [bit_deep/A_website.md](bit_deep/A_website.md): every page, 109 news posts from 2025–26, 89 podcast episodes, 17 current theses, a reaction-speed table.
- [bit_deep/B_positions_and_fund_docs.md](bit_deep/B_positions_and_fund_docs.md): 13F history, HANSAINVEST reports, factsheet feed, ETF, and a position-history verdict.
- [bit_deep/C_press.md](bit_deep/C_press.md): dated press timeline 2017–2026, Beckers' views, criticism.
- [bit_deep/D_people_hiring.md](bit_deep/D_people_hiring.md): leadership, the AI and engineering team, job postings 2024–26.

**Checked by hand against primary sources in this session:**
- The 13F filing record on EDGAR (CIK 2053305).
- The "Frontier Labs" section of the 6 Nov 2026 flagship update, which is loaded by script from the Webflow CDN.

**Paywalled or blocked:** Citywire, Handelsblatt and Fonds professionell (content came via mirrors or BIT reposts), and DocSend memos (403). No FT, Bloomberg or Reuters coverage of BIT itself was found.

## 1. Seven findings that matter for the case

1. **Frontier-lab health is already a direct input to their portfolio calls.** The 6 Nov 2026 flagship update (Oldenkott) has a section headed *Frontier Labs*. Its evidence:
   - OpenAI cut its round from $30bn to $20bn and its target valuation from $1.4tn to $1.25tn (FT, 30 Oct).
   - Anthropic's quarterly revenue growth slowed from over 140% to about 45% (Bloomberg, 15 Oct).
   - The Anthropic S-1 warns growth will slow.
   
   These facts are part of the case behind 18% cash and the "financing quality" stance. *Verified against the primary text.*
2. **They are slow when they publish, but fast in a crisis.** Comparing event dates with BIT's public reaction (A §2.4, 20 events):
   - The monthly podcast lags 1–4 weeks.
   - Research memos lag 1.5–4 months.
   - Only the drawdown update came within 1–11 days of its triggers.
   
   This is the gap our system closes. The design doc can quote it: "these 4 facts reached BIT 7–22 days after they were public; our pipeline surfaces them on day 0–1."
3. **Compute contracts are priced line by line.**
   - IREN↔Anthropic terms (about $22m per MW over 5 years, 90% prepaid) are their main rebuttal to fears about AI financing.
   - IREN is about 9% of the flagship and fell about 46% in October.
   
   A **lab compute-contract ledger** is therefore a position-critical feature, not a nice-to-have.
4. **They read safety and pace events as a shift in the compute mix.**
   - The Q3 quarterly connects Amodei's "Pace the Frontier", OpenAI's sandbox escape and NVIDIA's agent-safety platform to less GPU training and more memory, storage, security and DPU demand.
   - Beckers (Handelsblatt, 10 Nov 2026): a safety incident could cause a "big shock", even outside the AI trade.
   - So `safety_event` must be a first-class alert type for PMs.
5. **Beckers holds the labs directly.**
   - He holds OpenAI and Anthropic privately (OMR, Mar 2026).
   - The relaunched crossover fund bought pre-IPO Anthropic, OpenAI and Open Evidence (podcast, 3 Sep 2026).
   - He will join the Anthropic IPO "only in a limited amount" (Handelsblatt, 10 Nov).
   - Lab KPIs matter to them twice: through public holdings and through private marks.
   - The crossover fund does not appear in the UCITS fund documents, which is expected.
6. **The AI team is small, so the system must run itself.** Since Oct 2025 the firm has called itself "AI-first":
   - There is no central AI team; each team has an "AI champion".
   - Almost all staff have company-paid Claude Code.
   - About 15 agents check portfolio risk daily (Wibbe on the *Kollegin KI* podcast; Beckers Bets 2 Apr 2026).
   - The engineering core:
     - Carlos Bielsa, Chief AI Officer (ex-GMV/ESA flight dynamics).
     - Vlad Gheorghe, AI Engineer, "LLM Systems": evals and observability. His GitHub has MCP servers and Claude Code tooling.
     - Satya Mishra, Director of Engineering.
     - Ryan Krog, Technical Chief of Staff.
   - The open hire is "Engineer – Data & Platforms" (Databricks/AWS).
   - **Implication:** the output must be operable with no hand-holding, and consumable by their agents: MCP, Databricks-friendly exports.
7. **What the job posts say about "Aion":**
   - Building blocks: agent loops, tools, memory and retrieval, and "skills" that run Python sidecars.
   - Outputs: scores, alerts and signals.
   - Evaluation: against ground-truth datasets, with "honest" statistics and humans in the loop.
   - LLMOps: versioning, fallbacks, scheduled runs, cost control and benchmarking models per task.
   
   Bielsa's line: asking AI alone to build a portfolio "gets you consensus, by definition". Our alerts should state the **delta against consensus**, not the news.

## 2. Their current theses (Nov 2026): what we route alerts against
From A §7, with quotes and URLs there. Seed `theses.yaml` from these (ARCHITECTURE §4.9):

| # | Thesis | Lab signals that support (+) or challenge (−) it |
|---|---|---|
| T1 | Compute is the binding constraint; demand exceeds supply | + lab capacity deals, rationing, waitlists; − lab growth slowing, rounds cut |
| T2 | Token growth is the structural driver | + OpenRouter/agent token data, price cuts that lift volume |
| T3 | Financing quality separates winners from losers | + prepaid contracts, investment-grade counterparties; − lab funding shortfalls, contract delays (Nscale/MSFT) |
| T4 | Existing data-centre capacity gains value as new builds slow | + moratoria (Texas), grid delays |
| T5 | Frontier labs decelerating, capital still available | lab KPI tracker (ARR, QoQ growth, cash, S-1 deltas) |
| T6 | Memory and NAND are strategic; KV-cache offload | + long-context and agent-memory papers and releases, cache-pricing changes |
| T7 | Safety shifts the infrastructure mix to memory, storage, security and DPUs | safety incidents, evaluator access, training pauses |
| T8 | A controlled pace is good for investors | lab pace commitments, regulation |
| T9 | Sovereign AI is price-inelastic demand | model-access and export-control events, national compute programmes |
| T10 | Chinese open models pressure US lab margins | open-weight releases with Artificial Analysis rank and cost per task |
| T11 | Off-balance-sheet financing turns compute into an asset class | SPV/lease deals, hyperscaler RPO disclosures |
| T12 | Software splits into moat/data vs replaceable SaaS | lab vertical-agent launches (moat threats to app holdings) |
| T14 | The application layer catches up | agent SDKs, frontier capability jumps |
| T16 | Agents are the third phase and drive infrastructure | agent-platform launches, agent token share |

Also listed by BIT, not lab-driven: T13 uneven value capture, T15 bitcoin miners' power as an AI asset, T17 "no bubble".

**Single-source claim to handle carefully:** BIT's Sovereign AI memo says a US order made Anthropic switch off two models for foreign users on 12 Jun 2026. Only BIT's footnote supports this. Verify it before using it as an example.

## 3. Holdings sensitivity to frontier-lab news (from B and 01)
- **Most sensitive:** IREN (~9%, Anthropic and Microsoft contracts), MU / SK Hynix / SIMO / SNDK (memory theses T6, T7), AMZN (Anthropic partner, ~9%), MSFT (OpenAI; exited in Q1 2026, re-added by Oct), LITE (optical), NVDA (re-added in Q3), and the neocloud and miner names in the Crypto Leaders fund.
- **Moat-threat side:** Hinge Health, Navan and software names (T12).
- **13F changes over the last six quarters:** see B §1, the quarter-on-quarter table.

## 4. Can their position history be rebuilt for a backtest? Yes, at quarterly or half-year granularity
Verdict from B, with the 13F record verified on EDGAR:

| Source | What it gives | Limits |
|---|---|---|
| SEC 13F (CIK 0002053305) | Quarterly US-listed longs + options, firm-wide, 92–113 lines | Filed 39–43 days after quarter end. **Q2 2020–Q4 2024 were all filed late, on 2025-02-12**, so they were not public at the time and a replay must use the filing date. Misses non-US names (AUTO1, Infineon, BESI: about 10% of the flagship) |
| HANSAINVEST annual and semi-annual reports | Every holding plus shares bought and sold per period, including positions opened and closed within it. Flagship fund 1806, five reports for 2024–26 | No trade dates; 6-month snapshots. Heavy turnover: in 2025 the flagship sold 7.6m IREN shares and ended with 2.9m |
| Factsheets / anevis JSON | Top 10 + position count, monthly comment, **daily NAV since 2019** | No archive of past months (Wayback has nothing usable) |
| Quarterlies / updates | Dated narrative trades ("raised NVDA and MSFT") | Selective; older ones are on DocSend |
| Active ETF (Aug 2026) | A share class of the flagship | No daily holdings file found |

**Feasible test:** do lab signals in a quarter precede BIT's position changes in the next 13F or semi-annual report, for about 25 AI names? Daily NAV can be used to estimate timing within a period.
- **Held-out quarter:** the **Q3 2026 13F, due 16 Nov 2026**. The Q3 quarterly and the Oct factsheet predict MSFT, NVDA and LITE re-adds.
- **Not feasible:** day-level lead/lag claims, or attributing trades to one fund.
- **Start now:** save a daily snapshot of the factsheet JSON, so the forward test has a real record.

This fits as an extra proxy in ARCHITECTURE §8.7/§8.10: "did the system flag the drivers of BIT's own re-positioning?" Present it as a sanity check, not as alpha.

## 5. Corrections and updates to 01_bit_capital.md
- **Leadership since Dec 2025:**
  - Beckers and Oldenkott are **joint CIOs**.
  - Wibbe and Thom are managing directors.
  - Krawinkel moved to the Advisory Board.
  - Bielsa's appointment is dated Sep 2025 on his own site and Dec 2025 in the press release `[?]`.
- **Pre-IPO Anthropic/OpenAI:** now supported by the podcast (3 Sep 2026) and Handelsblatt (10 Nov 2026). Previously `[?]`.
- **Citywire article date:** BIT reposted it on 9 Sep 2026, but it was likely first published around Jun 2026 `[?]`.
- **Q2 2026:** the flagship returned +62.6%, ranked #2 in Handelsblatt's tech-fund table. BIT Defensive Growth lost 15.2% in Q3, with about 31% volatility.
- **Expansion targets** named in press: Switzerland, Singapore, USA.
- **History:** about −50% in 2022, from a €1.8bn peak (Nov 2021). Over €3bn today.

## 6. What this changes in our design (applied 2026-11-12 in ARCHITECTURE v0.4 and FEATURES v0.4)
1. **Promote the lab compute-contract ledger and lab-financials tracker (FEATURES C10) from P1 to P0.** These are the exact facts behind BIT's 6 Nov calls.
2. **Seed `theses.yaml` with T1–T16 above**, so every PM alert says *supports / challenges* one of these theses.
3. **Add a "time-to-BIT" metric to the eval:** our first alert date against BIT's first public reaction (A §2.4). That makes 20 events with known BIT dates, a ready-made and client-specific lead-time benchmark.
4. **Add the 13F/report position-change check** (§4) as a proxy, with the Q3 2026 13F as a held-out test.
5. **Write the PM digest as a footnoted memo, optionally in German,** matching BIT's house format. Every claim carries a dated source, as their own updates do.
