# BIT Capital — who they are and why Frontier Lab Intelligence matters to them

> **Updated 2026-11-12:** see [11_bit_capital_deep.md](11_bit_capital_deep.md) for deeper research and corrections (§5). The main ones: joint CIOs since Dec 2025, and the pre-IPO Anthropic/OpenAI holdings are now supported by the podcast and Handelsblatt.

Research date: 2026-11-11. Most facts are self-reported by BIT Capital (website, factsheets, Q3 2026 quarterly). `[✓]` = re-checked against the primary source; `[?]` = sources conflict or unverified.

## Firm basics
- **BIT Capital GmbH** ("Berlin Investment Technologies"), founded 2017 by **Jan Beckers** (Founder & CIO, ex-Fyber co-founder). HQ Dircksenstraße 4, 10179 Berlin. https://bitcap.com/en/team `[✓]`
- **AUM ≈ €3.0bn** — "largest German asset manager specialized in actively managed technology equity funds". https://bitcap.com/en `[✓]` (one subagent saw €3.2bn elsewhere `[?]`)
- **~50 employees**, of which **10 engineers, data scientists and product managers** under the Chief AI Officer. https://bitcap.com/en `[✓]`
- Founder + team invested >10% of AUM in own funds.
- Regulatory: funds are German UCITS/AIFs; KVG is **HANSAINVEST** (Hamburg, BaFin-supervised), portfolio management outsourced to BIT Capital; custodian Donner & Reuschel. Flagship is SFDR Art. 8. https://fondswelt.hansainvest.com/uploads/documents/jahresbericht/JB_1914_BIT_Global_Fintech_Leaders_2025-04-30.pdf
- Swiss distribution since Jan 2025. Beckers also runs Ocean Investment (family office) and committed €50m to the GTR AI Safety Fund (Sep 2026): https://live.deutsche-boerse.com/news/German-Tech-Investor-Jan-Beckers-Commits-50-Million-to-Reduce-Risks-from-Advanced-AI-9d899262-5edd-4e48-a13f-8ae4f37cf92f

## Fund lineup (https://bitcap.com/en/investmentprodukte)
| Fund | Launch | ISIN | Strategy |
|---|---|---|---|
| **BIT Global Technology Leaders** (flagship, €1,468.6m on 30.10.2026 `[✓]`) | 2019-01-02 | DE000A2N8127 | Concentrated (~28 names) global tech & AI infra, Active Share >90% |
| BIT Global Technology Leaders UCITS ETF (active ETF, Xetra BCT1) | 2026-08-03 | DE000A4231H9 | Same portfolio, ETF wrapper |
| BIT Global Leaders | 2020-11-02 | DE000A2QDRW2 | Sector-agnostic tech beneficiaries |
| BIT Aggressive Growth (ex-Global Fintech Leaders, renamed 1 Jul 2026) | 2021-05-03 | DE000A2QJLA8 | Offensive tech core + early-stage satellites |
| BIT Defensive Growth | 2024-06-28 | DE000A3EKR38 | Tech with risk discipline |
| BIT Global Multi Asset | 2025-04-28 | DE000A40J9Z0 | Multi-asset growth |
| BIT Global Crypto Leaders | 2021-09-01 | DE000A3CNGM3 | Crypto equities + ≤25% crypto ETPs |
| BIT Crypto Core / Crypto Opportunities / Global Technology Opportunities | various | — | AIFs |

`[?]` Beckers Bets #87 description mentions holding **pre-IPO Anthropic and OpenAI** via a "new crossover fund" — not confirmed in fund documents.

## Portfolio — where lab signals land
Global Technology Leaders top 10 (30.10.2026, factsheet `[✓]`): **Amazon 9.4%, IREN 8.7%, Micron 6.1%, Hinge Health 5.2%, TSMC 4.8%, Microsoft 4.8%, Navan 4.6%, Lumentum 4.5%, Silicon Motion 4.3%, Freeport 3.7%.**
Factsheet: https://documents.anevis-solutions.com/bitcap/BIT_Global_Technology_Leaders_R-I_EN_ultimo.pdf

Other funds (factsheets, same date): Global Leaders adds SK Hynix, Nvidia, Samsung, Infineon; Aggressive Growth leads with SK Hynix 9.8%; Crypto Leaders is ~50% bitcoin miners pivoting to AI/HPC hosting (IREN, HUT, WULF, RIOT, CIFR, APLD). 13F Q1 2026 adds GOOGL, AMD; recent buys FCX, Bloom Energy, Sunrun. https://arkolith.com/fund/bit-capital-gmbh-2053305.md

**Thematic exposure map**
| Theme | Tickers | Lab signal that moves it |
|---|---|---|
| Neoclouds / AI-DC power | IREN, HUT, WULF, CIFR, APLD, (CRWV as reference credit) | Lab compute offtake deals, GW announcements, financing stress |
| Memory & storage | MU, SK Hynix, Samsung, SIMO | Long context, KV-cache, agent/inference mix, eval workloads |
| Optical / foundry / GPU | LITE, TSM, NVDA, AMD | Cluster size, training runs, custom silicon teams |
| Hyperscalers (lab partners) | AMZN↔Anthropic, MSFT↔OpenAI, GOOGL↔DeepMind/Anthropic | Model launches, revenue run-rates, partnership changes |
| Power & materials | BE, RUN, FCX, Zijin | Data-center build-outs, power deals |
| AI security / agent governance | CRWD, RBRK | Safety incidents, agent sandboxing, evaluator access |

## How they invest
- **"Human x AI Investment Platform"**, 8 steps: bottom-up ideation → leaders selection → fundamental research → **network intelligence** → risk framework → high-conviction weightings → valuation discipline → dynamic rotation. Final decision is human. https://bitcap.com/en/investmentansatz `[✓]`
- Data scale (pages disagree `[?]`): 80 TB raw data/day, 2.4 PB/month (approach page) vs "3.1 PB" (homepage); 500M–>1bn LLM tokens/month across **>30 AI processes**; **>75% of trades influenced** by systematic data signals `[✓]`.
- Tools: proprietary "BIT Forecast" KPI models (predict quarterlies), an AI agent producing earnings analyses/models, daily KPI monitoring, "Devil's Advocate" reviews for positions >5% NAV.
- **The AI Engineer role** (expired posting): reports to **Carlos Bielsa (Chief AI Officer)**, alongside AI Engineer Vlad Gheorghe; builds **"Aion"**, an agentic research platform used daily by the investment team; LLM pipelines → scores, alerts, signals; evals, LLMOps, cost control, per-task model selection. Stack: Python, SQL, AWS, Databricks, Anthropic Managed Agents, Codex, Claude Code. https://app.qureos.com/jobs/ai-engineer-mfd-1783090212315
- Press on this: Citywire (9 Sep 2026) "Inside the AI strategy supercharging BIT Capital tech fund's 1,029% return". https://citywire.com/elite-companies/news/inside-the-ai-strategy-supercharging-bit-capital-tech-fund-s-1029-return/a2497502

## What they are saying about frontier AI right now
- **Q3 2026 Equity Quarterly, "Autonomy Is Good, Control Is Better"**: opens with frontier-lab events (Amodei's "We Must Pace the Frontier", an OpenAI agent sandbox-escape incident, evaluator access, NVIDIA agent-safety platform). Thesis: slower frontier training could dampen GPU demand while evals/monitoring lift **memory, storage, security, DPUs**. Explains July 2026 semis cut and re-entry. https://cdn.prod.website-files.com/69bd7c9589138451dfb753be/6af49cadc1d8292d6408ef3e_6af49c85ad76d1c662dc4f8e_BIT_Capital_Equity_Quarterly_Q3_2026_EN.pdf
- **October 2026 commentary** `[✓]`: "Signs of slowing growth at some frontier labs temporarily added to demand concerns"; neocloud sell-off (IREN largest detractor); AI financing worries; hyperscaler 2027 capex still rising.
- Market update 9 Nov 2026 (buying where financing doesn't depend on capital markets): https://bitcap.com/en/news/aktuelle-information-zur-marktlage
- Research notes: "Sovereign AI: compute is the new raison d'état" (1 Oct 2026); "AI infrastructure: from off-balance-sheet financing to asset class" (21 Sep 2026). https://bitcap.com/en/news
- **Beckers Bets podcast** (https://bitcap.com/en/beckers-bets-podcast): #87 "Anthropic's $2 Trillion IPO", #88 "AI under control: what a slowdown means", #89 "Opportunities after the AI sell-off".
- Handelsblatt interview with Marcel Oldenkott, "all signs point to acceleration" (May 2026): https://www.handelsblatt.com/audio/handelsblatt-invest/invest-fondsmanager-oldenkott-zu-ki-alle-anzeichen-stehen-auf-beschleunigung/100221381.html

## Performance (Q3 2026 report, R-I, EUR, net)
Global Technology Leaders: Q3 −7.0%, YTD +27.3%, 3y +241.7%; fiscal 2022 −53.7%; ~30% volatility since launch. October 2026: Aggressive Growth −11.0%, Crypto Leaders −20.5%. Handelsblatt "Best Fund Managers 2026" ranked Ingo Lupatelli / Aggressive Growth #1 in global equities.

## Key people
| Person | Role | Relevance to this system |
|---|---|---|
| Jan Beckers | Founder & CIO | Top-down AI-cycle calls; podcast voice on labs |
| Marcel Oldenkott | Managing Director, Systematic Strategies, Macro, Risk, Data Eng. (Co-CIO per Dec 2025 release; not confirmed on team page `[?]`) | Macro/risk consumer; Q3 quarterly author |
| **Carlos Bielsa** | Managing Partner & **Chief AI Officer** `[✓]` | Hiring manager; owns Aion; AI-team audience |
| Ingo Lupatelli | Fund manager, head of Equity Research | Core PM audience |
| Ha Duong | Crypto fund manager | Miner→neocloud names depend on lab compute deals |
| Benjamin Kauper | Director Systematic Strategies | Could consume structured signals |
| Vlad Gheorghe | AI Engineer | Future teammate; AI-team audience |

Sources: https://bitcap.com/en/team, Dec 2025 leadership release https://bitcap.com/en/news/10587-2-4d5b2

## Implications for the case
1. **Users.** PM side: Beckers, Oldenkott, Lupatelli, equity research, Ha Duong (crypto/neocloud). AI side: Bielsa, Gheorghe, i.e. the Aion team. Marketing/podcast is a bonus consumer.
2. **The killer use case is their current debate**: *are frontier labs slowing, and does compute demand shift from GPUs to memory/storage/security?* The system should surface lab revenue/growth signals, compute and financing deals, training-pace/safety events, and inference-vs-training mix shifts, mapped to IREN/MU/SK Hynix/TSM/LITE/AMZN/MSFT/GOOGL/CRWD.
3. **Talent moves** matter as leading indicators of new compute buyers (stealth labs) and capability shifts.
4. **AI-team framing** should plug into Aion: new models, prices, agent SDKs (Anthropic Managed Agents, Codex), eval methods, and per-task model routing.
5. **Compliance angle**: regulated fund → every claim cited to a primary source, every alert reproducible as-of its timestamp.
