# B — Can BIT Capital's position history (2024–2026) be rebuilt from public sources?

Research date 2026-11-12. Builds on `../01_bit_capital.md` and does not repeat it. Every source below was fetched live unless marked otherwise. `[?]` = unverified or inferred. Working files (raw XML/PDF/JSON, parsers) are in the session scratchpad and are not in the repo.

## TL;DR verdict
**Yes, partly.** Three public layers can be combined into a usable, point-in-time position history:
1. **SEC 13F (firm-wide, quarterly, ~40-day lag)**: complete for **Q2 2022 to Q2 2026** (17 quarters). Covers US-listed longs plus listed options, aggregated across all BIT funds.
2. **HANSAINVEST annual and semi-annual reports (fund-level, every 6 months, 1–4 months' lag)**: these give **full holdings with share counts and the period's gross buys and sells for every security**, including closed positions and non-US names. This is the best source, but it has no trade dates.
3. **Monthly factsheets and the anevis JSON**: top 10 weights, position count and sector/region/asset mix at each month-end, plus a **daily NAV series**. Only the current month is live, and almost none of it is archived.
4. **Quarterly reports**: dated narrative trade signals at roughly week-level timing ("reduced semis at beginning of July").

A **daily** position history is **not** available. The active ETF is a share class of the flagship fund and shows only the top 10 monthly; no daily holdings or PCF was found. The feasible backtest is an **event study at quarterly or half-year granularity on the direction of net position changes**, with month-end top-10 weights and dated quarterly commentary as finer-grained anchors.

---

## 1. SEC 13F-HR — BIT Capital GmbH
- **CIK 0002053305**, file no. 028-24935, Dircksenstraße 4, Berlin. https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0002053305&type=13F `[✓]`
- Submissions JSON: https://data.sec.gov/submissions/CIK0002053305.json `[✓]`
- **Backfill:** BIT registered with the SEC and on **2025-02-12 filed 19 back-dated 13F-HRs covering Q2 2020 to Q4 2024** at once. Since then it has filed on schedule. Those historical 13Fs were therefore **not public at the time**, so a backtest using 13F as a "public signal" must not use them before 2025-02-12. They are still fine as ground truth for what BIT held.
- Other filings: N-PX (proxy votes; 2025-08-28 and 2026-08-28); Schedule 13G for COMPASS Pathways 5.9% (2026-10-28), 13G/A for Freenome 1.2% (2026-08-05), and 13G for Perceptive Capital Solutions 8.3% (2026-02-11). Schedule 13Gs are dated event signals (crossing 5%), but they are rare. URLs follow `https://www.sec.gov/Archives/edgar/data/2053305/<acc>/primary_doc.xml`.
- **Format:** XML information table (`informationTable`) with issuer, CUSIP, value (USD), shares, put/call, discretion = SOLE and voting = None. `otherIncludedManagersCount = 0`, so it is a single filer that **aggregates every BIT fund and mandate**. It cannot be split into individual funds.
- **Lag (on-schedule filings):** 39–43 days after quarter end. **Q3 2026 13F is not filed yet** (deadline Sat 14 Nov, so Mon 16 Nov 2026).

### Filing table (live 13Fs plus the 2024 backfill)
"Lines" counts CUSIP × put/call rows after merging duplicates. "Opt" = put or call lines. Value is the sum of reported values in USD; option lines are reported at the underlying's notional.

| Period | Filed | Accession | Lines | Opt | Reported value |
|---|---|---|---|---|---|
| 2024-03-31 | 2025-02-12 (backfill) | 0002053305-25-000017 | 108 | 12 | $1.35bn |
| 2024-06-30 | 2025-02-12 (backfill) | 0002053305-25-000018 | 102 | 12 | $1.28bn |
| 2024-09-30 | 2025-02-12 (backfill) | 0002053305-25-000019 | 109 | 13 | $1.08bn |
| 2024-12-31 | 2025-02-12 | 0002053305-25-000020 | 113 | 13 | $1.26bn |
| 2025-03-31 | 2025-05-09 | 0002053305-25-000021 | 107 | 22 | $1.17bn |
| 2025-06-30 | 2025-08-08 | 0002053305-25-000023 | 92 | 12 | $1.73bn |
| 2025-09-30 | 2025-11-10 | 0002053305-25-000026 | 110 | 20 | $2.92bn |
| 2025-12-31 | 2026-02-11 | 0002053305-26-000001 | 104 | 17 | $2.72bn |
| 2026-03-31 | 2026-05-13 | 0002053305-26-000003 | 92 | 16 | $2.07bn |
| 2026-06-30 | 2026-08-12 | 0002053305-26-000006 | 97 (primary_doc `tableEntryTotal` 97) | 15 | $3.38bn |

Earlier quarters, Q2 2022 to Q4 2023, also exist, with 95–147 lines each. The Q2 2020 to Q1 2022 information tables were not downloaded because EDGAR returned 503 under rate limiting, but they are listed in the index. 13f.info shows the Q2 2026 value excluding options as $2.917bn: https://13f.info/manager/0002053305-bit-capital-gmbh

### Latest 13F (Q2 2026, as of 2026-06-30): top 30 lines by reported value
| # | Issuer | Type | $m | % of reported |
|---|---|---|---|---|
| 1 | Amazon | **Call** | 329.3 | 9.8 |
| 2 | IREN | sh | 321.6 | 9.5 |
| 3 | Amazon | sh | 222.4 | 6.6 |
| 4 | Micron | sh | 211.6 | 6.3 |
| 5 | Robinhood | sh | 198.9 | 5.9 |
| 6 | SanDisk | sh | 195.0 | 5.8 |
| 7 | TSMC ADR | sh | 163.9 | 4.9 |
| 8 | Marvell | sh | 150.2 | 4.5 |
| 9 | Navan | sh | 119.2 | 3.5 |
| 10 | Figure Technology | sh | 117.7 | 3.5 |
| 11 | Silicon Motion | sh | 116.4 | 3.5 |
| 12 | Oscar Health | sh | 97.5 | 2.9 |
| 13 | Hinge Health | sh | 95.9 | 2.8 |
| 14 | Freeport-McMoRan | sh | 90.6 | 2.7 |
| 15 | COMPASS Pathways | sh | 89.8 | 2.7 |
| 16 | Ciena | sh | 82.8 | 2.5 |
| 17 | Intel | sh | 80.7 | 2.4 |
| 18 | TeraWulf | sh | 69.4 | 2.1 |
| 19 | Nokia ADR | sh | 61.3 | 1.8 |
| 20 | NVIDIA | sh | 51.7 | 1.5 |
| 21 | Hyperliquid Strategies | sh | 44.9 | 1.3 |
| 22 | Keel Infrastructure | sh | 44.0 | 1.3 |
| 23 | IREN | Call | 35.9 | 1.1 |
| 24 | SQM ADR | sh | 27.6 | 0.8 |
| 25 | Affirm | sh | 27.0 | 0.8 |
| 26 | Albemarle | sh | 19.6 | 0.6 |
| 27 | Robinhood | Call | 17.4 | 0.5 |
| 28 | Galaxy Digital | sh | 16.6 | 0.5 |
| 29 | Cipher Digital | sh | 15.6 | 0.5 |
| 30 | Hut 8 | sh | 15.5 | 0.5 |

The tail holds about 67 small lines: crypto miners (APLD, CORZ, BTDR, RIOT, HIVE, CLSK), roughly 25 small biotech names (BIT Biotech/AIF sleeves), and option overlays (MSTR put and call, CRCL, MSFT, AVGO, GOOGL, CSCO and COIN calls). Microsoft appears only as calls ($7.1m); Lumentum is $1.5m.

### Quarter-on-quarter changes by CUSIP (selected AI and frontier-relevant names)
| Quarter | New / added (examples) | Exited / cut (examples) |
|---|---|---|
| Q1 2024 | AMD, AVGO, TSM, MU (×2.7), NVDA (×2.5), SNPS, MDB, HOOD | MSFT ×0.10, SHOP, UBER, Apple, WOLF, TeraWulf exit |
| Q2 2024 | NVDA ×6.4, TSM ×7.9, MSFT ×7.1, CORZ, WULF, Reddit | AMD, AVGO, SNPS, MDB, TSLA exits |
| Q3 2024 | AMD, AVGO, AMAT, MRVL, CRWD, RBRK, QCOM, PANW, IREN calls | TSM ×0.19, MSFT ×0.05, MU calls |
| Q4 2024 | MSFT ×9.2, AMZN ×2.7, CRWD ×2.5, SOUN, Skywater | Apple, Rubrik, CORZ cut |
| Q1 2025 | NET, NVDA calls and puts, TSM ×2.7, PANW ×6.7 | NVDA ×0.06, MSFT ×0.13, AMZN ×0.47, MRVL exit |
| Q2 2025 | NVDA ×33, AVGO ×103, AMD ×182, TSM ×7.8, GOOGL new, CRWV **put** | AMAT, BNTX exits |
| Q3 2025 | MSFT ×30, PANW ×27, RBRK ×28, SNOW, DDOG, GOOGL calls, MU calls ×146 | IREN ×0.36, AVGO ×0.24, MU ×0.47, AMZN ×0.25 |
| Q4 2025 | GOOGL ×10, INTC, LITE, PSTG, COHR, SITM, APLD | AMD ×0.30, SNOW, CORZ exit |
| Q1 2026 | AMZN ×6.3, AMD ×5.9, MU calls ×336, Navan, Nokia, Bloom, Sunrun, FCX, Tower | **MSFT common ×0.01**, AVGO ×0.08, META ×0.07, CRWD, PANW, RBRK, NOW, DDOG, SNOW exits |
| Q2 2026 | **SanDisk, Marvell, Silicon Motion, Ciena, ARM, ALAB, NBIS, Semtech, KLAC, Entegris**, Navan ×23, HOOD ×23, IREN calls ×4.2 | AMD, AVGO, META, MSFT common, Coherent, Tower, Bloom ×0.08, LITE ×0.09, GOOGL ×0.03 |

**Cross-check against fund documents:** the Q1 2026 13F MSFT exit matches the flagship H1 2026 report, which lists MSFT as fully sold. The 30 Oct 2026 factsheet shows MSFT back at 4.8% and LITE at 4.5%, and the Q3 2026 quarterly says "NVIDIA and Microsoft, whose positions we had increased as part of rebuilding our exposure". So **the Q3 2026 13F due 16 Nov should show MSFT, LITE and NVDA re-adds**. It can serve as a held-out test quarter.

Caveats: multiple share classes (GOOGL/GOOG) and corporate actions (Iris Energy → IREN, MARA rename, Cipher Mining → Cipher Digital) need a CUSIP/ISIN map. Option lines report the underlying notional, not delta.

**Third-party 13F mirrors**
| Site | Status 2026-11-12 | Note |
|---|---|---|
| 13f.info | ✓ live, Q2 2026 | Free table and history, value excluding options. https://13f.info/manager/0002053305-bit-capital-gmbh |
| arkolith | ✓ but **stale (Q1 2026)** | "Top 10 of 76 long-equity positions" teaser. https://arkolith.com/fund/bit-capital-gmbh-2053305.md |
| WhaleWisdom | page loads, content is JS/paywalled | https://whalewisdom.com/filer/bit-capital-gmbh |
| HedgeFollow | ✓ page exists | https://www.hedgefollow.com/funds/BIT+Capital+GmbH |
| Fintel | ✗ Cloudflare 403 | https://fintel.io/i/bit-capital-gmbh |
| Morningstar fund holdings | ✗ not fetched (empty 202) | — |

All of them derive from the same 13F, so they add nothing beyond EDGAR. **Use EDGAR directly.**

## 2. Monthly factsheets and the anevis data feed
- PDF: `https://documents.anevis-solutions.com/bitcap/<Fund>_<ShareClass>_EN_ultimo.pdf`, for example [GTL R-I](https://documents.anevis-solutions.com/bitcap/BIT_Global_Technology_Leaders_R-I_EN_ultimo.pdf) and [ETF](https://documents.anevis-solutions.com/bitcap/BIT_Global_Technology_Leader_UCITS_ETF_EN_ultimo.pdf). The URL is **overwritten every month ("ultimo")**, so there is no dated URL. `[✓]`
- Content (30.10.2026, 3 pages): **top 10 only, with weights**, plus **number of positions (28)**, asset mix (equity 90.7 / crypto 2.0 / cash and derivatives 7.3), currency, region and sector splits, fund assets (€1,468.6m), and the month's commentary.
- **Machine-readable feed:** `https://documents.anevis-solutions.com/bitcap/<ISIN>.json` (DE000A2N8127, DE000A2QJLA8 and DE000A4231H9 all return 200). It contains `topSecuritiesTable` (top 10 weights to 1e-15 precision), allocation tables, `additionalData.monthlyComment` (DE/EN), and **`lineChartData`: the daily NAV series from 2019-01-02 to 2026-11-11 (2,003 points)**. The JSON's `fund_volume` reads €1,339.7m (current), while the PDF shows €1,468.6m at month-end. `[✓]`
- **Archive depth: practically none.** Wayback CDX for `documents.anevis-solutions.com/bitcap/*` has **8 captures in total**: the directory index (403) and two Defensive Growth PDFs plus two JSONs from 2026-07-09. There are **no captures of the GTL or Aggressive Growth factsheets**. http://web.archive.org/cdx/search/cdx?url=documents.anevis-solutions.com/bitcap/*&output=json
- Older HANSAINVEST-hosted factsheets are sparsely archived (2022–2023 only, for example `fs_retail/202307BITGlobalInternetLeaders30R_I.pdf`) via the CDX on `fondswelt.hansainvest.com/uploads/documents/*`.
- **Implication:** the month-end top-10 history from 2024 to 2026 cannot be rebuilt from public archives. It must be **captured going forward** by snapshotting the JSON and PDF monthly (and the JSON daily, since the top 10 may change intra-month `[?]`). Fund-data aggregators (fondsweb, fonds-super-markt, Morningstar) may hold monthly top-10 snapshots `[?]`, but these were not verified.
- The **daily NAV** is fully available from the JSON (and from HANSAINVEST historic prices). That makes **returns-based holdings inference** possible: regress daily fund returns on candidate constituents, with semi-annual holdings as priors, to estimate weight changes between reports.

## 3. HANSAINVEST annual (JB) and semi-annual (HJB) reports — best source
**They contain the full "Vermögensaufstellung"** (every security: ISIN, holding at period end, **purchases/additions and sales/disposals in the period, in shares**, price, market value and % of fund). They also contain **"Während des Berichtszeitraums abgeschlossene Geschäfte, soweit sie nicht mehr in der Vermögensaufstellung erscheinen"** (every security bought and/or sold in the period that is no longer held, with purchase and sale quantities), plus derivatives such as Nasdaq-100 puts. **There are no trade dates or prices per trade**: only period totals. `[✓]` (parsed from the PDFs)

- Flagship **BIT Global Technology Leaders = HANSAINVEST fund no. 1806** (formerly "BIT Global Internet Leaders 30"). FY = calendar year: JB at 31 Dec, HJB at 30 Jun.
- **BIT Aggressive Growth = fund 1914** (formerly "BIT Global Fintech Leaders"). FY ends 30 Apr: JB at 30 Apr, HJB at 31 Oct.
- URL pattern: `https://fondswelt.hansainvest.com/uploads/documents/{jahresbericht|halbjahresbericht}/{JB|HJB}_<fundno>_<name>_<YYYY-MM-DD>.pdf`. The names and date formats are inconsistent (`2024_12_31` vs `2024-12-31`). The download center (`/de/downloads-und-formulare/download-center?isin=…`) is a JS datatable whose AJAX endpoint returned an empty `{"draw":1}` to curl. Files were found via search and Wayback CDX.

| Fund | Report date | URL | Pages | Holdings parsed | Published (PDF created / server Last-Modified) |
|---|---|---|---|---|---|
| GTL 1806 | 2024-06-30 HJB | [link](https://fondswelt.hansainvest.com/uploads/documents/halbjahresbericht/HJB_1806_BIT_Global_Internet_Leaders_30_2024-06-30.pdf) | 24 | 33 | 2024-08-14 / 2024-08-28 |
| GTL 1806 | 2024-12-31 JB | [link](https://fondswelt.hansainvest.com/uploads/documents/jahresbericht/JB_1806_BIT_Global_Internet_Leaders_30_2024_12_31.pdf) | 55 | 38 | 2025-04-24 |
| GTL 1806 | 2025-06-30 HJB | [link](https://fondswelt.hansainvest.com/uploads/documents/halbjahresbericht/HJB_1806_BIT_Global_Technology_Leaders_2025-06-30.pdf) | 24 | 31 | 2025-08-01 / 2025-08-19 |
| GTL 1806 | 2025-12-31 JB | [link](https://fondswelt.hansainvest.com/uploads/documents/jahresbericht/JB_1806_BIT_Global_Technology_Leaders_2025-12-31.pdf) | 55 | 34 | 2026-04-22 |
| GTL 1806 | **2026-06-30 HJB** | [link](https://fondswelt.hansainvest.com/uploads/documents/halbjahresbericht/HJB_1806_BIT_Global_Technology_Leaders_2026-06-30.pdf) | 25 | 26 (+39 closed) | 2026-07-21 / 2026-08-04 |
| GTL 1806 | 2023-12-31 JB, 2023-06-30 HJB, 2022 | via Wayback CDX (`JB_1806_BIT_Global_Internet_Leaders_30_2023-12-31.pdf` etc.) | — | not parsed | — |
| AG 1914 | 2024-04-30 JB | [link](https://fondswelt.hansainvest.com/uploads/documents/jahresbericht/JB_1914_BIT_Global_Fintech_Leaders_2024-04-30.pdf) | 28 | 22 | 2024-07-30 |
| AG 1914 | 2024-10-31 HJB | [link](https://fondswelt.hansainvest.com/uploads/documents/halbjahresbericht/HJB_1914_BIT_Global_Fintech_Leaders_2024-10-31.pdf) | 13 | 27 | 2024-12-16 / 2024-12-19 |
| AG 1914 | 2025-04-30 JB | [link](https://fondswelt.hansainvest.com/uploads/documents/jahresbericht/JB_1914_BIT_Global_Fintech_Leaders_2025-04-30.pdf) | 31 | 22 | 2025-07-25 |
| AG 1914 | 2025-10-31 HJB | [link](https://fondswelt.hansainvest.com/uploads/documents/halbjahresbericht/HJB_1914_BIT_Global_Fintech_Leaders_2025-10-31.pdf) | 15 | 28 | 2025-11-11 / 2025-12-05 |
| AG 1914 | **2026-04-30 JB** | **not found**: 404 for the guessed names `JB_1914_BIT_Aggressive_Growth_2026-04-30.pdf` and `…Global_Fintech_Leaders_2026-04-30.pdf` on both hosts | — | — | should exist since about Aug 2026 `[?]` |

Holdings counts come from a heuristic parser and are ±2. The pypdf text order varies by layout, so the closed-trade parse only worked for three of the GTL reports. The section header is present in all nine. Lag: HJB is published about 3–7 weeks after period end; JB about 3–4 months after (legal maxima: 2 and 4 months).

**Example: flagship H1 2026 (1 Jan–30 Jun 2026), from the HJB.** All quantities are in shares.
| Holding (% NAV) | Held 30.06 | Bought H1 | Sold H1 |
|---|---|---|---|
| Amazon 10.43% | 790,734 | 758,863 | 66,541 |
| Micron 8.64% | 137,383 | 128,960 | 212,277 |
| IREN 8.53% | 3,384,388 | 1,664,369 | 1,182,807 |
| SanDisk 5.96% | 52,953 | 69,140 | 16,187 |
| Robinhood 5.00% | 894,608 | 1,414,591 | 931,163 |
| Marvell 4.80% | 314,430 | 424,888 | 110,458 |
| TSMC 4.57% | 182,965 | 64,441 | 122,353 |
| **Infineon 4.40% (not in 13F)** | 896,961 | 896,961 | 0 |
| Hinge Health 4.21% | 940,037 | 118,574 | 1,010,852 |
| Oscar 4.15% | 2,566,874 | 485,074 | 1,179,243 |
| **AUTO1 4.14% (not in 13F)** | 2,852,630 | 0 | 428,431 |
| Silicon Motion 3.44%, Navan 2.97%, Freeport 2.89%, Ciena 2.72%, Figure 2.63%, Intel 2.42%, NVIDIA 2.40%, Nokia 2.12%, **BESI 1.91% (not in 13F)**, … | | | |

Closed during H1 2026 (39 securities, for example): AMD (bought 279,591, sold 341,212), **Microsoft (sold 76,041)**, Meta, Alphabet A, Broadcom, Palo Alto, Rubrik, Netskope, Datadog, Coherent, ASML, Tower, Astera Labs, Entegris, Bloom Energy and Sunrun (both bought and fully sold within H1), BitMine, **Lumentum (bought 31,643, sold 51,329)**, Alibaba, InPost, GCL Poly, Luckin, and a VanEck crypto ETN.

**Key insight: turnover is huge relative to the snapshots.** In FY 2025 the flagship bought 5.38m and sold 7.61m IREN shares while ending at 2.90m. In H1 2026 it bought 1.27m and sold 1.29m Intel. Round-trips that open and close inside a period (Bloom, Sunrun, AFRM, BMNR, ALAB in H1 2026) are **visible only in the closed-trades list, with no timing**. Snapshot-to-snapshot differencing therefore understates trading activity by a large factor.

## 4. bitcap.com quarterlies and commentaries (dated narrative signals)
- **Equity and Crypto Quarterlies, Q1 2025 to Q3 2026**, are listed at https://bitcap.com/en/news (paginated `?9a0e5da7_page=N`). Slugs: `/en/news/bit-capital-quartalsbericht-equity-q{1..4}-{2025,2026}`, with `-2` variants for the other language. `[✓]`
- Only **Q3 2026** has a direct CDN PDF ([link](https://cdn.prod.website-files.com/69bd7c9589138451dfb753be/6af49cadc1d8292d6408ef3e_6af49c85ad76d1c662dc4f8e_BIT_Capital_Equity_Quarterly_Q3_2026_EN.pdf), 14 pages). **Older quarterlies sit behind DocSend** (for example Q2 2026 links https://docsend.com/view/9mjb7d8nsqs39cht), which may require an email address. They were not fetched.
- The Q3 2026 PDF has explicit trade language with coarse timing: "reduced our semiconductor exposure at the beginning of July and increased our cash position"; NVIDIA and Microsoft positions "increased as part of rebuilding our exposure"; "first initiated a position in Silicon Motion in the second quarter and increased it further in the third quarter during the share price correction following the half-year results". **About 3–6 dated trade statements per quarterly** `[?]` (based on one document).
- **Monthly commentary** (one paragraph per fund) appears in the factsheet and `monthlyComment` in the JSON. It names contributors and detractors, sometimes adds ("selectively using lower prices to add exposure"), and rarely names specific trades. **Not archived** beyond the current month (see §2).
- Ad hoc notes such as "Aktuelle Information zur Marktlage" (2026-11-09) name no trades on the public teaser: https://bitcap.com/en/news/aktuelle-information-zur-marktlage
- Podcasts (Beckers Bets) and press (Citywire, Handelsblatt) carry occasional dated position statements. They would need NLP extraction and are not verified here.

## 5. Active UCITS ETF (DE000A4231H9, Xetra BCT1)
- **It is not a separate portfolio.** "The BIT Global Technology Leaders UCITS ETF is not a separate fund but a share class of the BIT Global Technology Leaders" (BIT ETF page FAQ). https://bitcap.com/en/fonds/bit-global-technology-leaders-active-ucits-etf `[✓]` Boerse Online also calls it "eine Anteilsklasse des BIT Global Technology Leaders": https://www.boerse-online.de/nachrichten/fonds/35-prozent-pro-jahr-tech-investor-bringt-flaggschiff-fonds-als-aktiven-etf-an-die-boerse-20406232.html
- **No daily holdings or PCF was found.** The ETF page offers only the KID and the "ultimo" factsheet (top 10, 28 positions, monthly). The anevis JSON for the ETF ISIN carries the same top 10 as the R-I class. justETF shows no holdings section (fund size €13m): https://www.justetf.com/en/etf-profile.html?isin=DE000A4231H9. extraETF lists 22 stocks with a top 10 of Amazon, IREN, NVIDIA, Micron, TSMC, Meta, Microsoft, Figure, Hinge and Silicon Motion (59.45%), with no date and Morningstar as the source. **Meta is in that list even though the HJB shows it fully sold in H1, so the snapshot is stale or mixed `[?]`**: https://extraetf.com/de/etf-profile/DE000A4231H9
- German active ETFs on Xetra may use a non-transparent model with iNAV, and that appears to apply here `[?]`: no evidence of daily disclosure, and no Deutsche Börse holdings file was found. **The hoped-for daily position history from August 2026 is not available publicly.** The ETF's daily iNAV and NAV add nothing beyond the fund's daily NAV.

## 6. Coverage and bias summary
| Source | Scope | Granularity | Lag | History | Format | Main biases |
|---|---|---|---|---|---|---|
| 13F-HR | Firm-wide (all funds and AIFs) | Quarter-end | 39–43 d | Q2 2020 to Q2 2026 (pre-2025 backfilled 2025-02-12) | XML | US-listed 13(f) securities only, so it misses AUTO1, Infineon, BESI, SK Hynix, Samsung, HelloFresh, Zijin, crypto ETPs and pre-IPO; longs plus listed options only (no shorts or swaps); options shown at notional; not split by fund; misses intra-quarter round-trips |
| HJB/JB | Per fund | Half-year snapshot plus **period gross buys and sells per security** | 3 wk to 4 mo | ≥2022 for 1806 and 1914 | PDF (awkward to parse) | No trade dates; 6-month resolution; flows are gross totals |
| Factsheet/JSON | Per fund | Month-end top 10 and position count; daily NAV | ~1–10 d | **Current month only** (NAV back to 2019) | PDF + JSON | Top-10 truncation (about 55–60% of NAV); no archive |
| Quarterlies | Firm/fund narrative | Event, ~week-level | 2–6 wk | Q1 2025 onward (older ones via DocSend) | PDF | Selective, survivorship-flattering, sparse |
| 13G | Firm | Event (>5% stake) | ≤45 d | 2026 onward | XML | Only 3 small-cap names |
| ETF | Same as flagship | Monthly top 10 | — | Since 2026-08-03 | PDF | No daily holdings found |

## 7. Recommended reconstruction method
1. **Security master:** map CUSIP and ISIN to ticker (OpenFIGI), handling renames such as IRIS→IREN, MARA, CIFR→Cipher Digital, MSTR→Strategy and Everpure.
2. **Firm-level panel from 13F:** shares per CUSIP per quarter, Q1 2024 to Q2 2026, plus Q3 2026 when it is filed on about 16 Nov. Derive new, add (>1.5×), trim (<0.5×) and exit events dated **[quarter start, quarter end]**, with a public-availability date equal to the filing date. Separate common stock from option lines.
3. **Fund-level panel from HJB/JB (1806 and 1914):** five semi-annual snapshots each from 2024 to 2026, with holdings, period buys and sells, and closed trades. Use this to (a) add non-US names, (b) attribute 13F changes to the flagship, and (c) flag intra-period round-trips.
4. **Interval narrowing:** intersect intervals from the three layers. For example, MSFT is sold in H1 2026 (HJB) and its common stock is gone by 31 Mar (13F), so the exit happened in Q1 2026. Month-end top-10 snapshots from now on, and quarterly statements ("beginning of July"), narrow the window further.
5. **Optional daily inference:** returns-based style regression of daily NAV (anevis JSON) on held constituents, using a rolling 20–40-day window constrained by the interval bounds. This gives a noisy estimate of when large positions moved. Validate it on Q3 2026 against the forthcoming 13F and the Oct factsheet.
6. **Forward capture (start now):** a daily cron to snapshot the anevis `<ISIN>.json` for all funds, the factsheet PDFs, the bitcap news list and EDGAR. This builds the dated archive that does not exist publicly.

## 8. Feasible backtest
- **Question that can be answered:** "Did a frontier-lab signal in window W precede a **net** change in BIT's position in ticker X, observed at the next quarter-end (13F) or half-year (HJB)?" Treat it as an **event study with interval-censored trade dates**: about 10 quarters × roughly 30–60 AI-relevant tickers, scored on the direction and size of the change.
- **Recommended test set:** the 2025–2026 AI names (NVDA, AMD, AVGO, MU, SNDK, SIMO, MRVL, TSM, LITE, CIEN, MSFT, GOOGL, AMZN, META, IREN, WULF, CIFR, APLD, CORZ, NBIS, CRWD, RBRK, PANW, DDOG, SNOW). Hold out **Q3 2026** (13F on 16 Nov, plus the Oct factsheet and Q3 quarterly) to check whether lab-slowdown signals in Jul–Sep 2026 preceded the July semis cut and the MSFT, NVDA and LITE re-adds.
- **Not feasible:** day-level lead/lag claims, intra-quarter round-trip timing, short or hedge positions beyond listed options, or fund-specific attribution from 13F alone.
- **Biases to state in any result:** 13F covers US-listed longs only and is published 40+ days late; pre-2025 13Fs were backfilled and not public in real time; the 13F is firm-wide, not flagship; options appear at notional; factsheets truncate at the top 10 and have no archive; HJB/JB give 6-month snapshots without dates and their gross flows reveal heavy intra-period turnover, so a "no change" between snapshots is weak evidence of no trading; quarterly narrative is selective.
