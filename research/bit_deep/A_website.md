# A — bitcap.com, read exhaustively (website track)

Research date: 2026-11-12. Scope: everything public on https://bitcap.com (EN under `/en`), starting from https://bitcap.com/sitemap.xml, plus pages the sitemap does not list but the site links to or loads. This file builds on `01_bit_capital.md` and `10_bitcap_site_dashboards.md` and does not repeat them. Fund documents and holdings belong to the B_* file.

**Notation.** Every fact carries its URL. `[?]` marks something unverified or inferred. "Event → post" gives the lag in days. German originals are translated unless quoted; quotes are kept to 15 words or fewer.

**Method.**
- `curl` on the sitemap (701 URLs) and on all 27 pages of the news listing (`/en/news?9a0e5da7_page=1..27`, 313 items).
- `curl` on every 2025–2026 detail page.
- Many investor-communication pages are **JS shells**. Their text comes from a CDN `.txt` file fetched by a `*-loader-vN.js` script, so I fetched those files directly.
- Jobs come from the Personio XML feed `https://bitcap.jobs.personio.com/xml?language=en`.
- DocSend links (the full quarterlies before Q2 2026 and the research memos) return 403 and were not read.

---

## 0. Headline findings for the Frontier Lab Intelligence case

1. **Frontier-lab health is now an explicit input to their macro calls.**
   - The 6 Nov 2026 flagship update has a section literally titled **"Frontier Labs"**. Its evidence:
     - the cut in OpenAI's round size and valuation (FT, 30 Oct);
     - Anthropic's revenue growth slowing from >140% QoQ to ~45% QoQ (Bloomberg, 15 Oct);
     - the growth caveat in Anthropic's S-1 (26 Oct).
   - From these it concludes that demand-side growth is slowing.
   - Source: Nov 2026 update, `cdn…/6af17ebea05471bf529ffe81_aktuelle-information-gtl-november-2026-v3.txt`, loaded by https://bitcap.com/en/aktuelle-information-bit-global-technology-leaders-november-2026
2. **They price lab compute contracts line by line.** IREN's expanded Anthropic deals are worth **~$22m/MW over 5 years with 90% customer prepayment**, and ~$40m/MW for a shorter contract. The prepayment is used as the rebuttal to fears about how the AI build-out is financed (same source).
3. **Lab safety and pace events are read as signals about the compute mix.** The Q3 quarterly opens with:
   - Amodei's "We Must Pace the Frontier" (12 Sep 2026);
   - an OpenAI agent escaping its sandbox over DNS (OpenAI Alignment blog, 20 Sep 2026);
   - permanent evaluator access;
   - NVIDIA OpenShell/Sentry (28 Sep 2026).

   The conclusion: a slower frontier means less demand for GPU training but more demand for memory, storage, security and DPUs. Source: Q3 web report, https://bitcap.com/en/quartalsbericht-equity-q3-2026
4. **Restrictions on model access count as demand signals.** The Sovereign AI memo (dated 28 Jul 2026, posted 1 Oct) builds its whole thesis on one event: the US government ordered Anthropic to switch off **"Claude Fable 5 and Mythos 5"** for all foreign users overnight (Anthropic press release, 12 Jun 2026). Source: https://bitcap.com/en/research-spotlight-souveraene-ki
5. **They benchmark labs with the same third-party sources a tracker would ingest.** Cited sources include:
   - Artificial Analysis (Intelligence Index and cost per task: Kimi K3 at $0.94 vs Claude Opus 4.8 at $1.80);
   - OpenRouter agent-token volumes (×14 from Feb to Aug 2026);
   - prediction markets (Anthropic IPO timing);
   - the S-1;
   - the OpenAI Alignment blog and the NVIDIA technical blog;
   - the International AI Safety Report.

   See §2.3.
6. **Reaction speed is the gap a product could close.**
   - The podcast runs monthly (first Thursday) and typically reacts 1–4 weeks after an event.
   - Research spotlights lag 1.5–4 months and are often published on the news page weeks after their own date.
   - Only the crisis update (6 Nov) was fast: 1 day after IREN's results, 7 days after the FT/OpenAI report, 11 days after the S-1.

   See §2.4.
7. **They hold the labs directly.** Beckers says on the podcast that a newly launched BIT crossover fund holds **pre-IPO Anthropic, OpenAI and OpenEvidence** (episode #87). The Nov update says their "crossover" work gives them sight of "numerous financing rounds". Both are self-reported; neither appears in UCITS documents `[?]`.
8. **The investor-communication pages appear to be built with Claude.** The hidden Q2 2026 report page loads a "Bundled Page" (`__bundler/template`, `x-dc`). The page text includes "Website-Vorschlag · Webflow-Integration … 2 Layout-Varianten … Referenz in Chat". That strongly suggests an Anthropic Claude design/artifact export pasted into Webflow `[?]` (inference from markup; the vendor is not named). Source: https://bitcap.com/quartalsbericht-q2-2026 → `cdn…/6a68b01fa57496fd73e076aa_quartalsbericht-q2-2026-v10.txt`

---

## 1. Page inventory

The sitemap (https://bitcap.com/sitemap.xml) lists 701 URLs: each page in DE (root) and EN (`/en/...`). That is 35 static/landing pages and 313 news posts per language. Webflow reported last publish on "Wed Nov 11 2026" in the HTML comment.

### 1a. Static pages (EN)
| URL | What it is |
|---|---|
| https://bitcap.com/en | Home: founder story, "AI-native investment platform", €3.0bn AuM, 3 pillars (bottom-up research, Human x AI co-intelligence, highly active PM), **10 case studies** (Micron, IREN, Hims, Livongo, Futu, Carvana, Trade Desk, Robinhood, Reddit, …) describing the *data signal* behind each call |
| https://bitcap.com/en/team | Culture, core values (Discipline, Meritocracy, Will to win, Curiosity), leadership team (12), stats (6 PhDs, 15 nations, 1 ex-ESA rocket scientist), Personio-fed jobs widget |
| https://bitcap.com/en/investmentansatz | Investment approach with the 5 interactive dashboards (covered in 10_) |
| https://bitcap.com/en/investmentprodukte | Product overview (10 funds incl. UCITS ETF) |
| https://bitcap.com/en/karriere | Careers: Personio widget, career@bitcap.com, kununu 4.7/5 (18 reviews), Glassdoor 5/5 (7) |
| https://bitcap.com/en/news | News & publications, filter Press/Podcast/Research/Quarterly, 27 pages × ~12 |
| https://bitcap.com/en/beckers-bets-podcast | Podcast hub: 89 Beckers Bets episodes plus 2 third-party items |
| https://bitcap.com/en/newsletter | HubSpot newsletter sign-up ("analyses, insights … on tech, AI, markets") |
| https://bitcap.com/en/haeufig-gestellte-fragen-zum-investieren | Investing FAQ (generic retail education) |
| https://bitcap.com/en/kontakt | Contact |
| https://bitcap.com/en/search | Site search |
| https://bitcap.com/en/impressum | Imprint |
| https://bitcap.com/en/privacy-policy | Privacy (DE: /datenschutz) |
| https://bitcap.com/en/beschwerdemanagement | Complaints management |
| https://bitcap.com/en/interessenkonflikte | Conflicts of interest |
| https://bitcap.com/en/barrierefreiheit | Accessibility |
| https://bitcap.com/en/nachhaltigkeitsinformation | Sustainability (SFDR) info |
| https://bitcap.com/en/fonds/bit-global-technology-leaders | Flagship fund page (anevis widgets, HANSAINVEST docs, factsheet link) |
| https://bitcap.com/en/fonds/bit-global-technology-leaders-active-ucits-etf | Active UCITS ETF (BCT1) |
| https://bitcap.com/en/fonds/bit-global-leaders | Fund page |
| https://bitcap.com/en/fonds/bit-aggressive-growth | Fund page (ex-Fintech Leaders) |
| https://bitcap.com/en/fonds/bit-defensive-growth | Fund page |
| https://bitcap.com/en/fonds/bit-global-multi-asset | Fund page |
| https://bitcap.com/en/fonds/bit-global-crypto-leaders | Fund page |
| https://bitcap.com/en/fonds/bit-crypto-core | Fund page (AIF) |
| https://bitcap.com/en/fonds/bit-crypto-opportunities | Fund page (AIF) |
| https://bitcap.com/en/fonds/bit-global-technology-opportunities | Fund page (AIF/SICAV-FIS) |

### 1b. Long-form "landing" pages (JS shell + CDN text; German content even under /en)
| URL | Content | Doc date |
|---|---|---|
| https://bitcap.com/en/aktuelle-information-bit-global-technology-leaders-november-2026 | "Aktuelle Information" on the flagship by Oldenkott: AI sell-off, frontier labs, Texas moratorium, three building blocks, 18% cash | 6 Nov 2026 |
| https://bitcap.com/en/quartalsbericht-equity-q3-2026 | Q3 Equity quarterly "Autonomie ist gut – Kontrolle ist besser" | 30 Sep 2026 |
| https://bitcap.com/en/quartalsbericht-crypto-q3-2026 | Q3 Crypto quarterly "Der Boden kam früher als erwartet" | 30 Sep 2026 |
| https://bitcap.com/en/quartalsbericht-equity-q3-2026-R / `…crypto-q3-2026-R` | Retail variants (same loader pattern) `[?]` not separately read | — |
| https://bitcap.com/en/research-spotlight-jenseits-der-bilanz | Research Spotlight on off-balance-sheet financing (Oldenkott & Dr. Joshua Traut) | 21 Sep 2026 |
| https://bitcap.com/en/research-spotlight-souveraene-ki | Research Spotlight "Souveräne KI" | 28 Jul 2026 |
| https://bitcap.com/en/tech-memo-nand-flash | Tech-Memo "KI sorgt für Comeback des Flash-Speichers" | Jun 2026 |
| https://bitcap.com/en/quartalsbericht-equity-q2-2026 | Shell with **no loader** (empty page) | — |

### 1c. Pages that exist but are not in the sitemap
| URL | Note |
|---|---|
| https://bitcap.com/quartalsbericht-q2-2026 | Q2 2026 Equity report; full text found via `6a68b039732ceb3b4d14dc54_q2-2026-loader-v11.js` (the "Bundled Page" above) |
| https://bitcap.com/en/news/bit-capital-equity-webinar-quartals-update-q3-2026 | 13 Oct 2026 webinar for professional investors; Zoom recording (German) |
| https://bitcap.com/en/login | Professional/private investor gate |

### 1d. Stack details not already in 10_
- Personio XML jobs feed.
- HubSpot portal 8420451, which also hosts press-release PDFs.
- DocSend for gated PDFs (quarterlies before Q2 2026, research memos, press releases).
- HANSAINVEST `fondsapi` for KID, prospectus and reports.
- anevis for factsheets (an "ultimo" PDF only, with no archive on the site).
- Zoom recordings and the Spotify and Apple podcast hosts.
- Old WordPress uploads still linked (`bitcap.com/wp-content/uploads/2025/12/…`).
- Podcast feedback address changed from `beckers-bets@financefwd.com` (≤ #88) to `beckers-bets@podstars.de` (#89), suggesting a new podcast producer `[?]`.

---
## 2. News & research section: every 2025–2026 post

### 2.1 Full list
The list was scraped from https://bitcap.com/en/news?9a0e5da7_page=1..27.
- DE/EN duplicate slugs (`…-2`) are merged, which leaves 109 entries from 2025-01-01 to 2026-11-09.
- The "Gist" column is the first line of each detail page. Several are German because the page itself is German.
- The listing date is the CMS date. The underlying document can be older (see §2.4).

**Notes on the list:**
- **Truncated bodies.** The detail pages for podcasts of 2 Apr 2026 and 5 Feb 2026 are cut off mid-sentence in the source HTML; this is a CMS bug.
- **Missing posts.** These do not appear in the news list:
  - the 13 Oct 2026 webinar (hidden URL);
  - the Tech-Memo NAND (June 2026);
  - the March 2026 "Aktuelle Information" titled "Beides geht nicht".

  The Nov 2026 update references the March 2026 one, but I could not find it anywhere public `[?]`.
- **Gated content.** Full research memos and quarterlies are on DocSend:
  - "AI ROI Research Memo: Overcapacity or Underestimated Demand?" (1 May 2026) https://docsend.com/view/8incjtv4qjbwbix5
  - "Is it all worth it? One year later" (15 Oct 2025) https://docsend.com/view/rycpuzuhuuxis9kd
  - Q1 2026 Equity https://docsend.com/view/8isermv7e59sr9ax

| Date | Type | Title | URL | Gist (first line of page) |
|---|---|---|---|---|
| 2026-11-09 | — | Aktuelle Information zur Marktlage | https://bitcap.com/en/news/aktuelle-information-zur-marktlage | Analyse des KI-Sell-Offs und Positionierung des BIT Global Technology Leaders-Portfolios. |
| 2026-11-05 | Podcast | Unfairly punished? The opportunities after the AI sell-off | https://bitcap.com/en/news/89-zu-unrecht-abgestraft-die-chancen-nach-dem-ki-ausverkauf | This time, Jan and Christoph discuss the October sell-off in AI stocks. It was triggered by the neoclouds, which are financing a large part of their expansion with debt.  |
| 2026-10-15 | — | Handelsblatt "Best Fund Managers 2026": Ingo Lupatelli & BIT Aggressive Growth ranked #1 in "Global Equities" | https://bitcap.com/en/news/handelsblatt-beste-fondsmanager-2026-ingo-lupatelli-bit-aggressive-growth-auf-rang-1-in-der-kategorie-aktien-welt | Ranking 2026: These fund managers are among the most renowned in the industry. |
| 2026-10-01 | Podcast | AI under control: What a slowdown means for investors | https://bitcap.com/en/news/88-ki-unter-kontrolle-was-ein-slowdown-fur-anleger-bedeutet | Better solid growth with safety controls than a rush that ends in a crash. |
| 2026-10-01 | Research | BIT Capital Research – Sovereign AI: Compute is the new raison d’état | https://bitcap.com/en/news/bit-capital-research---sovereign-ai-compute-ist-die-neue-staatsrason | There are only a few areas over which a state would never voluntarily relinquish control: national defence, its currency, its energy supply. Artificial intelligence is no |
| 2026-09-30 | Quarterly | BIT Capital Quarterly Report Crypto Q3 2026 | https://bitcap.com/en/news/bit-capital-quartalsbericht-crypto-q3-2026 | In our last quarterly report, we had anticipated a market bottom in the second half of the year. After US spot Bitcoin ETFs had still recorded outflows of USD 4.9 billion |
| 2026-09-30 | Quarterly | BIT Capital Quarterly Report Equity Q3 2026 | https://bitcap.com/en/news/bit-capital-quartalsbericht-equity-q3-2026 | In July, the unwinding of leveraged positions initially led to significant price corrections in semiconductor and AI infrastructure stocks. |
| 2026-09-21 | Research | BIT Capital Research – AI infrastructure: From off-balance-sheet financing to asset class | https://bitcap.com/en/news/bit-capital-research---ki-infrastruktur-von-ausserbilanzieller-finanzierung-zur-anlageklasse | How SPVs and compute futures are turning AI infrastructure into an asset class. |
| 2026-09-09 | Press | Citywire: "Inside the AI strategy supercharging BIT Capital tech fund’s 1,029% return" | https://bitcap.com/en/news/citywire-von-training-zu-inferenz-so-investiert-bit-capital-in-ki-aktien | BIT Capital’s Carlos Bielsa explains how AI with a human touch is enhancing the performance of the Global Technology Leaders fund, which has returned 1,029% since incepti |
| 2026-09-04 | Press | DAS INVESTMENT: BIT Global Technology Leaders ETF ranked #1 most popular ETF in August 2026 | https://bitcap.com/en/news/das-investment-bit-global-technology-leaders-etf-beliebtester-etfs-im-august-2026 | Every month, DAS INVESTMENT highlights market trends and presents the ETFs most popular with our readers. Here are the top 10 most-clicked ETFs from our database for Augu |
| 2026-09-04 | Press | Citywire: "SpaceX: The price at which a BIT Capital manager would (maybe) buy in." | https://bitcap.com/en/news/citywire-space-x-zu-diesem-preis-wurde-ein-bit-capital-manager-vielleicht-zuschlagen | BIT Capital manager Carlos Bielsa used to work as a rocket scientist—the perfect background for evaluating the hottest stock of the year. |
| 2026-09-03 | Podcast | Anthropic's $2 Trillion IPO: What Investors Need to Know Now | https://bitcap.com/en/news/87-anthropics-2-billionen-borsengang-was-anleger-jetzt-wissen-mussen | This time, Jan and Christoph discuss the IPO that half the tech world is waiting for: Anthropic. Annualized revenue has jumped from around $9 billion to over $65 billion  |
| 2026-08-28 | Press | BIT Capital ranked 4th out of 25 top asset managers in the PBF Monitor 2026 | https://bitcap.com/en/news/bit-capital-auf-platz-4-25-der-top-vermogensverwalter-im-pbf-monitor-2026 | The score is based on four "evaluation dimensions" comprising a total of 20 criteria. |
| 2026-08-22 | Press | F.A.Z.: "One of Germany's most successful funds is becoming an ETF" | https://bitcap.com/en/news/f-a-z-einer-der-erfolgreichsten-deutschen-fonds-wird-zum-etf | Private savings will soon be eligible for government subsidies, making it a worthwhile move for everyone. One of Germany's most successful funds will now also be availabl |
| 2026-08-18 | Podcast | FOCUS MONEY: "Margin Calls, Mega-Crash, AI Pivot: Bit Capital expert reveals where he's buying now" | https://bitcap.com/en/news/focus-money-margin-calls-mega-crash-ki-wende-bit-capital-profi-verrat-wo-er-jetzt-kauft | Semiconductors halved, margin calls in Korea, hyperscalers under pressure – and yet, Bit Capital expert Marcel Oldenkott sees genuine opportunities right now. |
| 2026-08-10 | Press | Institutional Money: "BIT Capital launches its successful fund as an active ETF" | https://bitcap.com/en/news/insitutional-money-bit-capital-rollt-erfolgsfonds-nun-auch-als-aktiven-etf-aus | The Berlin-based investment boutique is launching its first active ETF, based on the proven BIT Global Technology Leaders strategy. The ETF features lower management fees |
| 2026-08-10 | Press | Press Release: "BIT Capital makes successful flagship strategy available as an active ETF for the first time" | https://bitcap.com/en/news/presseinformation-bit-capital-macht-erfolgreiche-flaggschiff-strategie-erstmals-als-aktiven-etf-verfugbar-p | The BIT Global Technology Leaders Active UCITS ETF has been available for daily trading since August 3, 2026. |
| 2026-08-07 | Press | Fonds professionell: "BIT Global Technology Leaders: BIT Capital launches first active ETF" | https://bitcap.com/en/news/fonds-professionell-bit-global-technology-leaders-bit-capital-startet-ersten-aktiven-etf | The fund boutique BIT Capital is bringing its largest investment fund to the stock exchange. The BIT Global Technology Leaders fund, which has a volume of 1.5 billion eur |
| 2026-08-06 | Podcast | Fund Manager Beckers: Flagship fund now available as an ETF | https://bitcap.com/en/news/86-fondsmanager-beckers-flaggschiff-fonds-jetzt-als-etf | This time, Jan and Christoph discuss a July that tech investors would rather forget. The semiconductor index is down nearly 30 percent from its June high. For Jan, howeve |
| 2026-08-06 | Podcast | Podcast Kollegin KI: "How the AI-First Culture Works at Tech Investor Bit Capital" | https://bitcap.com/en/news/podcast-kollegin-ki-so-funktioniert-die-ai-first-kultur-bei-tech-investor-bit-capital | The Berlin-based fund manager is using AI to spot AI trends ahead of the competition. In this episode of "Kollegin KI," Max Mundhenke welcomes Peter Wibbe, Managing Direc |
| 2026-07-25 | Press | TiAM Fundresearch "AI is not a bubble" | https://bitcap.com/en/news/tiam-fundresearch-ki-ist-keine-blase | BIT Capital Managing Director and Co-CIO Marcel Oldenkott on the next growth phase of artificial intelligence, the restructuring of the fund range, and why technology inv |
| 2026-07-23 | Press | Handelsblatt "These tech funds have performed the best" | https://bitcap.com/en/news/handelsblatt-diese-tech-fonds-haben-am-besten-performt | Investors in technology sector funds saw higher returns in the second quarter than with any other major strategy. |
| 2026-07-21 | Press | comdirect Investment Talk: "The AI Boom on the Stock Market" | https://bitcap.com/en/news/comdirect-investment-talk-ki-boom-an-der-borse | When will the AI boom actually start to pay off – and how can investors tell if current high stock market valuations are still justified? |
| 2026-07-17 | Press | Fonds professionell "BIT Capital changes strategy and name" | https://bitcap.com/en/news/fonds-professionell-bit-capital-andert-strategie-und-namen | Rebranded: Berlin-based asset manager BIT Capital is expanding the investment universe of its thematic fund, BIT Global Fintech Leaders, and renaming it BIT Aggressive Gr |
| 2026-07-02 | Podcast | Fondsmanager Beckers: Wie der Memory-Supercycle weitergeht | https://bitcap.com/en/news/85-fondsmanager-beckers-wie-der-memory-supercycle-weitergeht | Dieses Mal sprechen Jan und Christoph über die aktuell spektakulärste Rally im KI-Markt: Speicherchip-Aktien. SK Hynix und Micron haben allein in diesem Jahr jeweils rund |
| 2026-06-30 | Quarterly | BIT Capital Quarterly Report Crypto Q2 2026 | https://bitcap.com/en/news/bit-capital-quartalsbericht-crypto-q2-2026-2 | The second quarter brought a noticeable normalisation to the markets. Previously, a technically driven factor rotation in the first quarter had also put pressure on techn |
| 2026-06-30 | Quarterly | BIT Capital Quarterly Report Equity Q2 2026 | https://bitcap.com/en/news/bit-capital-quartalsbericht-equity-q2-2026-2 | After the technically driven factor rotation in the first quarter, which affected even fundamentally strong technology stocks, the second quarter brought a clear normalis |
| 2026-06-29 | Press | Press Release: "Realignment of BIT Global Fintech Leaders / Renaming to BIT Aggressive Growth" | https://bitcap.com/en/news/presseinformation-neuausrichtung-bit-global-fintech-leaders-umbenennung-in-bit-aggressive-growth | – BIT Capital is strategically repositioning its thematic fund, BIT Global Fintech Leaders, and renaming it BIT Aggressive Growth. This rebranding reflects an adjustment  |
| 2026-06-24 | Press | DAS INVESTMENT "Co-Investmentchef Marcel Oldenkott: Wie der Markt zwischen KI-Blasenangst und Investitionszwang schwankt" | https://bitcap.com/en/news/das-investment-co-investmentchef-marcel-oldenkott-wie-der-markt-zwischen-ki-blasenangst-und-investitoionszwang-schwankt | Das Narrativ einer „KI-Blase“ ist präsenter denn je: Marcel Oldenkott ordnet die Debatte ein und äußert sich zu Infrastrukturinvestitionen und Monetarisierungspotenzial. |
| 2026-06-24 | Press | Press Release: "BIT Global Technology Leaders achieves tenfold increase in share value" | https://bitcap.com/en/news/presseinformation-bit-global-technology-leaders-erreicht-verzehnfachung-des-anteilwertes | – On May 11, 2026, the BIT Global Technology Leaders fund, managed by BIT Capital GmbH, reached a net asset value (NAV) of over 1,000 EUR per share for the first time. Th |
| 2026-06-13 | Press | WELT Podcast "Tech-Titan Jan Beckers  - neue Mag7 nach SpaceX und die 100x-Option" | https://bitcap.com/en/news/tech-titan-jan-beckers---neue-mag7-nach-spacex-und-die-100x-option | sprechen die Podcast-Hosts Holger Zschäpitz und Nando Sommerfeld mit dem Technologie-Versteher Jan Beckers von BIT Capital. Während Tech die Börse beherrscht, beherrscht  |
| 2026-06-04 | Podcast | Fund Manager Beckers: "The crypto market is waking up from hibernation" | https://bitcap.com/en/news/84-fondsmanager-beckers-der-kryptomarkt-erwacht-aus-dem-winterschlaf | In dieser Ausgabe sprechen Jan, Ha und Christoph über die Outperformance des BIT Global Crypto Leaders in einem schwierigen Marktumfeld. Während Bitcoin seit Jahresbeginn |
| 2026-05-22 | Press | TIAM Fundresearch "These are the top funds in May" | https://bitcap.com/en/news/tiam-fundresearch-das-sind-die-top-fonds-im-mai | Mit einem Plus von über 73 Prozent in den vergangenen zwölf Monaten löst der BIT Global Leaders R – I bei den Aktienfonds Welt den Kopernik Global All‑Cap Equity A USD al |
| 2026-05-14 | Press | WirtschaftsWoche Podcast "Have Bitcoin investors now weathered the worst?" | https://bitcap.com/en/news/wirtschaftswoche-podcast-haben-bitcoin-anleger-jetzt-das-schlimmste-uberstanden | Der Bitcoin hat in den vergangenen Wochen wieder ordentlich zugelegt. Seit Februar hat die Crypto-Währung gut ein Viertel an Wert gewonnen und dabei sogar die Marke von 8 |
| 2026-05-13 | Press | Handelsblatt Invest Podcast "Fund manager Oldenkott on AI: all signs point to acceleration" | https://bitcap.com/en/news/handelsblatt-invest-podcast-fondsmanager-oldenkott-zu-ki-alle-anzeichen-stehen-auf-beschleunigung | Der Co-Investment-Chef von BIT Capital erwartet weitere Schübe an der Börse, weil KI-Modelle zunehmend ganze Aufgabenpakete übernehmen. Das starke Comeback der Tech-Aktie |
| 2026-05-08 | Press | Allnews Schweiz "ROI de l'IA: surcapacité ou demande sous-estimée?" | https://bitcap.com/en/news/allnews-schweiz-roi-de-lia-surcapacite-ou-demande-sous-estimee | Les dépenses d'investissement des grandes entreprises technologiques atteignent des niveaux historiques et rappellent les bulles technologiques du passé. |
| 2026-05-08 | Press | Intelligent Investors "No AI bubble visible in the stock market" | https://bitcap.com/en/news/intelligent-investors | Eine KI-Blase am Aktienmarkt ist dem Berliner Asset Manager BIT Capital zufolge nicht zu erwarten – trotz stark gestiegener Investitionsausgaben von Unternehmen mit Bezug |
| 2026-05-07 | Podcast | Fund manager Beckers: "AI infrastructure currently knows only one direction – up" | https://bitcap.com/en/news/83-fondsmanager-beckers-ki-infrastruktur-kennt-derzeit-eigentlich-nur-den-weg-nach-oben | In this episode, Jan and Christoph discuss the latest earnings results from the major technology companies. Google Cloud grew by 63 percent, while AWS recorded its strong |
| 2026-05-06 | Press | F.A.Z.: "AI bubble: when everyone is talking about it, it isn't one" | https://bitcap.com/en/news/faz-ki-blase-wenn-alle-davon-reden-dann-ist-es-keine | Die wohlüberlegte Selektion am Aktienmarkt spricht gegen eine generelle Überbewertung |
| 2026-05-01 | Research | AI ROI Research Memo: Overcapacity or Underestimated Demand? | https://bitcap.com/en/news/ki-roi-research-memo-uberkapazitat-oder-unterschatzte-nachfrage | USD 661 billion in expected hyperscaler capex in 2026, more than USD 1 trillion by 2028, and an ongoing intense debate around a potential AI bubble. This brings one decis |
| 2026-04-16 | Press | Ronzheimer podcast "How are investors reacting to war, oil shocks, and Trump's next turn?" | https://bitcap.com/en/news/ronzheimer-podcast-wie-reagieren-investoren-auf-krieg-ol-schocks-und-trumps-nachste-wendung | Wenn Krieg und Trump die Märkte treiben, wittern Profis ihre Chance. Wie reagieren Investoren auf Krieg, Öl-Schocks und Trumps nächste Wendung? Paul Ronzheimer spricht mi |
| 2026-04-02 | Podcast | Fund manager Beckers: "AI agents will trigger the next infrastructure boom" | https://bitcap.com/en/news/fondsmanager-beckers-ki-agenten-loesen-den-naechsten-infrastruktur-boom-aus | In dieser Ausgabe sprechen Jan und Christoph über die anhaltenden Auswirkungen des Iran-Krieges auf Inflation und Zinsen. Jan stützt sich dabei auf Prediction Markets: Di |
| 2026-03-31 | Quarterly | BIT Capital Quarterly Report Equity Q1 2026 | https://bitcap.com/en/news/bit-capital-quartalsbericht-equity-q1-2026-2 | The start of 2026 was initially shaped by a clearly growth-friendly macro setup: fiscal stimulus, regulatory easing, and a supportive monetary policy met with moderately  |
| 2026-03-31 | Quarterly | BIT Capital Quarterly Report Crypto Q1 2026 | https://bitcap.com/en/news/bit-capital-quartalsbericht-crypto-q1-2026-2 | The start of 2026 was initially shaped by a clearly growth-friendly macro setup: fiscal stimulus, regulatory easing, and a supportive monetary policy met with moderately  |
| 2026-03-11 | Press | International Leader Schweiz "Entre disruption et rejet : ce que la crise du logiciel révèle sur le cycle d'investissement dans l'IA" | https://bitcap.com/en/news/international-leader-schweiz-entre-disruption-et-rejet-ce-que-la-crise-du-logiciel-revele-sur-le-cycle-dinvestissement-dans-lia | Par Marcel Oldenkott, directeur général, co-directeur des investissements chez BIT Capital |
| 2026-03-05 | Podcast | Fund manager Beckers: "The SaaSpocalypse has real reasons" | https://bitcap.com/en/news/fondsmanager-beckers-die-saaspocalypse-hat-reale-grunde | In dieser Ausgabe sprechen Jan und Christoph über die Erschütterungen an den Märkten und was dahinter steckt. Zum einen ordnet Jan den Iran-Krieg ein: kurzfristig Unsiche |
| 2026-03-04 | Press | OMR Podcast with Philipp Westermeyer "1,000 percent return: stock market update from the BIT Capital founder – from the AI hype to the software stock and Bitcoin crisis" | https://bitcap.com/en/news/omr-podcast-mit-philipp-westermeyer-1000-prozent-rendite-borsen-update-vom-bit-capital-grunder-von-ki-hype-bis-software-aktien--und-bitcoin-krise | Das große Börsen-Update mit Bit Capital-Gründer Jan Beckers hat sich inzwischen zu einer kleinen Tradition im OMR Podcast entwickelt. Dieses Mal blickt er auf ein Ausnahm |
| 2026-02-06 | Press | Handelsblatt Podcast Today "Bitcoin downturn – has the price floor been reached? An expert weighs in" | https://bitcap.com/en/news/handelsblatt-podcast-today-bitcoin-talfahrt---ist-der-kursboden-erreicht-experte-ordnet-ein | Viele Marktteilnehmer hatten auf eine von US-Präsident Donald Trump angekündigte staatliche Krypto-Reserve gehofft. Die wurde im vergangenen März zwar faktisch auch gesch |
| 2026-02-05 | Podcast | Fund manager Beckers: AI could disrupt industries faster than expected | https://bitcap.com/en/news/fondsmanager-beckers-ki-konnte-branchen-schneller-disruptieren-als-gedacht-podcast | In dieser Ausgabe haben Jan und Christoph einige wichtige Meldungen der letzten Wochen besprochen. Zum einen schätzt Jan die nervöse Marktreaktion auf die Nominierung von |
| 2026-02-02 | Press | WELT Podcast Alles auf Aktien "Bitcoin, Robinhood, Coinbase – Ha Duong reorders the crypto world" | https://bitcap.com/en/news/welt-podcast-alles-auf-aktien-bitcoin-robinhood-coinbase---ha-duong-sortiert-die-crypto-welt-neu | Ha Duong, Director Crypro-Strategies bei BIT Capital analysiert die vergangenen Bitcoin-Monate, vom Melania-Moment, über den Crash am 10. Oktober, bis ins Jetzt. Dann prä |
| 2026-01-22 | Press | TIAM Fundresearch "These are the best funds of 2025" | https://bitcap.com/en/news/tiam-fundresearch-das-sind-die-besten-fonds-2025 | Von Aktien Gobal über Aktien Technologie bis hin zu Multi-Asset-Fonds - TiAM FundResearch hat die Performance der wichtigsten Fondskategorien für 2025 ausgewertet. Das si |
| 2026-01-08 | Press | WirtschaftsWoche Podcast "Strategy and the near-removal from the MSCI World" | https://bitcap.com/en/news/wirtschaftswoche-podcast-strategy-und-der-beinahe-rauswurf-aus-dem-msci-world | Es war eine Nachricht, die viele Anleger im Krypto-Space aufschreckte: Strategy drohte der Rausschmiss aus wichtigen ETFs. Seit Oktober grassierte diese Sorge an der Wall |
| 2026-01-08 | Podcast | Fund manager Beckers: 2026 will be the year of selection | https://bitcap.com/en/news/fondsmanager-beckers-2026-wird-das-jahr-der-auslese-podcast | Jan Beckers und Ha Duong blicken auf ein starkes Jahr 2025 zurück. Die Techfonds von BIT Capital haben teilweise um die 40 % zugelegt. Jan Beckers erklärt, wie selektives |
| 2026-01-03 | Press | WELT Podcast Alles auf Aktien "What's next for tech? The bold forecast from Jan Beckers" | https://bitcap.com/en/news/welt-podcast-alles-auf-aktien-wie-gehts-weiter-mit-tech-die-wilde-prognose-des-jan-beckers | Wie geht’s mit den Technologieaktien weiter? Hält die Rallye bei Nvidia, Alphabet, Palantir & Co. wirklich an? Und wer könnte besser für eine Prognose geeignet sein als D |
| 2025-12-31 | Quarterly | BIT Capital Quarterly Report Equity Q4 2025 | https://bitcap.com/en/news/bit-capital-quartalsbericht-equity-q4-2025-2 | The fourth quarter of 2025 marked the volatile end to an eventful year. Geopolitical tensions, a temporary liquidity drain following the US government shutdown, and a Fed |
| 2025-12-31 | Quarterly | BIT Capital Quarterly Report Crypto Q4 2025 | https://bitcap.com/en/news/bit-capital-quartalsbericht-crypto-q4-2025-2 | The fourth quarter of 2025 marked the volatile end to an eventful year. Geopolitical tensions, a temporary liquidity drain following the US government shutdown, and a Fed |
| 2025-12-25 | Press | FOCUS Money podcast "Oracle, Nvidia, Google & Co.: who will win the AI crown and how investors can benefit" | https://bitcap.com/en/news/focus-money-podcast-oracle-nvidia-google-co-wer-die-ki-krone-gewinnt-und-wie-anleger-profitieren | Stehen wir kurz vor dem Platzen der nächsten großen Tech-Blase nach 2000? In der neuen Folge sprechen wir mit Marcel Oldenkart, CIO von Bit Capital, über die heißesten Fr |
| 2025-12-12 | Press | DAS INVESTMENT "These are the best global equity funds of the year" | https://bitcap.com/en/news/das-investment-das-sind-die-besten-globalen-aktienfonds-des-jahres | Das starke Börsenjahr 2025 geht dem Ende entgegen. Vor allem Technologie- und KI-Werte sowie Rüstungs‑, Energie- und Finanzaktien gehören zu den Gewinnern, während klassi |
| 2025-12-11 | Press | BIT Capital expands Management Board | https://bitcap.com/en/news/10587-2-4d5b2 | BIT Capital expands Management Board and sets course for strong growth |
| 2025-12-04 | Podcast | Fund manager Beckers: "The AI competition is picking up speed" | https://bitcap.com/en/news/fondsmanager-beckers-das-nvidia-monopol-beginnt-zu-brockeln | Jan Beckers war zum Zeitpunkt der Aufnahme auf der UBS Tech Conference in Arizona und berichtet, über die Stimmung (Spoiler: positiv) und die Themen, die die Branche dort |
| 2025-11-27 | Press | WirtschaftsWoche Podcast "Buy the Dip!? The deep dive on the Bitcoin crash" | https://bitcap.com/en/news/wirtschaftswoche-podcast-buy-the-dip-der-deep-dive-zum-bitcoin-crash | Crypto-Anleger haben einige Horrorwochen hinter sich. Innerhalb kurzer Zeit sind Bitcoin und Co. rapide abgestürzt. Formal betrachtet, ist der Crypto-Markt nun in den Bär |
| 2025-11-19 | Press | F.A.Z. "Why TSMC promises more than Nvidia" | https://bitcap.com/en/news/f-a-z-warum-tsmc-mehr-verspricht-als-nvidia | Jan Beckers ist einer der erfolgreichsten deutschen Tech-Investoren. Er erklärt, was ihm an Nvidia nicht mehr gefällt, warum er Perlen in der zweiten und dritten Reihe su |
| 2025-11-14 | Press | ZEIT "Everyone is talking about the crash. They are talking about opportunities" | https://bitcap.com/en/news/zeit-alle-reden-vom-crash-sie-reden-von-chancen | Ein Investor, ein Börsenstratege, ein Finanzprofessor: Drei Optimisten erklären, warum sie glauben, dass die Börsen weiter steigen. Und wann auch sie vorsichtig werden. |
| 2025-11-06 | Podcast | Why fund manager Jan Beckers sees no reasons for an AI bubble | https://bitcap.com/en/news/warum-fondsmanager-jan-beckers-keine-gruende-fuer-eine-ki-blase-sieht | Fondsmanager Jan Beckers hält die Angst vor einer KI-Blase überzogen. Er erklärt, warum hohe Investitionen in Chips und Cloud-Kapazitäten kein Übermut sind, sondern Wette |
| 2025-10-25 | Press | WELT Podcast Alles auf Aktien "The bull market thesis of Jan Beckers and his ETF idea" | https://bitcap.com/en/news/welt-podcast-alles-auf-aktien-die-bullenmarkt-these-des-jan-beckers-und-seine-etf-idee | In dieser Samstagsfolge von „Alles auf Aktien“ reden die Podcast-Hosts mit dem Überflieger des Jahres. Mit dem, der inmitten des Technologie-Booms der Beste ist. Er manag |
| 2025-10-15 | Research | BIT Capital AI ROI Research Memo: "Is it all worth it? One year later." | https://bitcap.com/en/news/ki-roi-research-memo-ist-es-das-alles-wert | Are Big Tech companies overextending themselves with their AI investments? In October 2024, Sequoia warned of an "AI bubble" – the Nasdaq 100 fell 12 percent at the time. |
| 2025-10-02 | Press | DAS INVESTMENT "Ethereum on the rise: BIT Capital fund manager sees crypto market at a turning point" | https://bitcap.com/en/news/das-investment-ethereum-steigt-auf-bit-capital-fondsmanager-sieht-kryptomarkt-am-wendepunkt | Das Produktivitätswachstum verlagert sich von Bitcoin zu Ethereum, sagt Ha Duong von BIT Capital. Was dem zweitwertvollsten Crypto-Asset starken Rückenwind gibt. |
| 2025-10-02 | Podcast | Fund manager Beckers: "The AI bull market continues" | https://bitcap.com/en/news/fondsmanager-beckers-der-ki-bullenmarkt-geht-weiter | In dieser Folge spricht Jan Beckers über die positive Stimmung auf einer Tech-Konferenz in San Francisco und erklärt, warum wir seiner Ansicht nach erst am Anfang eines g |
| 2025-09-30 | Quarterly | BIT Capital Quarterly Report Equity Q3 2025 | https://bitcap.com/en/news/bit-capital-quartalsbericht-equity-q3-2025-2 | After a first half-year marked by changing market phases, the third quarter of 2025 proved significantly more stable – with increasing steadiness and constructive sentime |
| 2025-09-30 | Quarterly | BIT Capital Quarterly Report Crypto Q3 2025 | https://bitcap.com/en/news/bit-capital-quartalsbericht-crypto-q3-2025-2 | After a first half-year marked by changing market phases, the third quarter of 2025 proved significantly more stable – with increasing steadiness and constructive sentime |
| 2025-09-04 | Podcast | Crypto expert Ha Duong: "Ethereum is having its ChatGPT moment" | https://bitcap.com/en/news/krypto-experte-ha-duong-ethereum-erlebt-gerade-seinen-chatgpt-moment-podcast | In dieser Folge von Beckers Bets spricht Moderator Christoph Damm mit Ha Duong, Krypto-Experte und Fondsmanager bei BIT Capital. Im Gespräch geht es um Powells Rede in Ja |
| 2025-09-03 | Press | ARD Update Wirtschaft | https://bitcap.com/en/news/ard-update-wirtschaft | BIT Capital Co-CIO und Managing Director Marcel Oldenkott im ARD Update Wirtschaft über den aktuellen KI-Investmentzyklus und die Rentabilität der hohen KI-Investitionen  |
| 2025-08-07 | Podcast | Fund manager Beckers: "We are at the beginning of a real AI bull market" | https://bitcap.com/en/news/fondsmanager-beckers-wir-stehen-am-anfang-eines-echten-ki-bullenmarkts-podcast | Jan Beckers sieht Künstliche Intelligenz als die größte Investmentchance dieser Dekade – und glaubt, dass der Markt das Ausmaß noch unterschätzt. In dieser Folge von Beck |
| 2025-07-03 | Podcast | Fund manager Beckers: "AI is driving the markets – and the real boom may still lie ahead" | https://bitcap.com/en/news/fondsmanager-beckers-ki-treibt-die-markte-und-der-grosse-boom-steht-vielleicht-erst-bevor | In der aktuellen Folge spricht Jan Beckers über den vielleicht wichtigsten Börsentreiber der nächsten Jahre: künstliche Intelligenz. Welche Produktivitätsfortschritte jet |
| 2025-07-01 | Press | Press Release: BIT Capital reviews the first year of BIT Defensive Growth | https://bitcap.com/en/news/presseinformation-bit-capital-zieht-jahresbilanz-zum-bit-defensive-growth | One Year of BIT Defensive Growth: Positive Review for BIT Capital's Defensive Growth Fund |
| 2025-06-30 | Quarterly | BIT Capital Quarterly Report Crypto Q2 2025 | https://bitcap.com/en/news/bit-capital-quartalsbericht-crypto-q2-2025-2 | The second quarter of 2025 began in the shadow of those macroeconomic burdens and political uncertainties that had already triggered a risk-off dynamic in the first quart |
| 2025-06-30 | Quarterly | BIT Capital Quarterly Report Equity Q2 2025 | https://bitcap.com/en/news/bit-capital-quartalsbericht-equity-q2-2025-2 | The second quarter of 2025 began in the shadow of those macroeconomic burdens and political uncertainties that had already triggered a risk-off dynamic in the first quart |
| 2025-06-21 | Press | WELT Podcast Alles auf Aktien "The bold forecasts of the crypto genius – a conversation with Ha Duong" | https://bitcap.com/en/news/welt-podcast-alles-auf-aktien-die-krassen-prognosen-des-krypto-genies---ein-gesprach-mit-ha-duong | Ha Duong, Director Crypto Strategies bei BIT Capital erklärt, was vielen kompliziert und kryptisch erscheint. Und doch geht er ins Detail und berichtet von der Circle-Coi |
| 2025-06-12 | Press | WirtschaftsWoche Podcast "Which crypto stocks are exciting right now" | https://bitcap.com/en/news/wirtschaftswoche-podcast-welche-crypto-aktien-jetzt-spannend-sind | Ein besseres Börsendebüt hätte sich der Stablecoin-Anbieter Circle kaum wünschen können. Nach dem Listing an der New Yorker Börse schoss der Aktienkurs zeitweise um 300 P |
| 2025-06-12 | Press | FOCUS MONEY "BIT Capital CIO Oldenkott: which technology stocks offer the greatest opportunities in the future" | https://bitcap.com/en/news/focus-money-bit-capital-cio-oldenkott-welche-technologie-aktien-in-zukunft-die-grossten-chancen-bieten | Wenn sich der Staub rund um den Zoll-Streit von Donald Trump legt, kommen wir an der Börse zurück in die einfache Welt der vergangenen Jahre – also einfach Big-Tech kaufe |
| 2025-06-05 | Podcast | Fund manager Beckers: "Stablecoins are the next killer application of the crypto world" | https://bitcap.com/en/news/fondsmanager-beckers-stablecoins-sind-die-naechste-killer-application-der-kryptowelt | Der Bitcoin hat im Mai ein neues Allzeithoch erreicht – auch dank politischem Rückenwind aus den USA. Warum sich die regulatorischen Rahmenbedingungen drehen, Stablecoins |
| 2025-05-24 | Press | Institutional Money • BIT Capital marks a first with the BIT Global Multi Asset fund | https://bitcap.com/en/news/institutional-money-bit-capital-sorgt-mit-bit-global-multi-asset-fonds-fuer-eine-premiere | The investment boutique BIT Capital is expanding its product universe. |
| 2025-05-23 | Press | BIT Capital launches first multi-asset fund | https://bitcap.com/en/news/pressemitteilung-bit-capital-legt-ersten-multi-asset-fonds-auf | BIT Capital Launches Multi-Asset Fund – Proven Research Alpha Meets Broad Asset Allocation |
| 2025-05-23 | Press | FONDS professionell • BIT Capital launches first multi-asset fund | https://bitcap.com/en/news/fonds-professionell-bit-capital-startet-ersten-multi-asset-fonds | Unter dem Slogan "Research-Alpha trifft auf breite Asset-Allokation" erweitert die in Berlin ansässige BIT Capital ihr Produktuniversum. |
| 2025-05-23 | Press | DAS INVESTMENT • BIT Capital launches first multi-asset fund | https://bitcap.com/en/news/das-investment-bit-capital-legt-ersten-multi-asset-fonds-auf | BIT Capital erweitert sein Portfolio und startet einen neuen Multi-Asset-Fonds mit flexibler Allokation zwischen Aktien, Anleihen, Edelmetallen und Crypto. |
| 2025-05-15 | Press | WirtschaftsWoche • The 250k forecast for Bitcoin | https://bitcap.com/en/news/wirtschaftswoche-die-250k-prognose-fuer-den-bitcoin | In dieser Folge des WirtschaftsWoche Podcasts "Bitcoin & Beyond" sprechen Podcast-Host Philipp Frohn und BIT Capital Crypto-Experte Ha Duong über das Comeback vom Bitcoin |
| 2025-05-07 | Press | DAS INVESTMENT • Jan Beckers on his investment idea: "Not sexy, but highly profitable" | https://bitcap.com/en/news/das-investment-jan-beckers-ueber-investment-idee-nicht-sexy-aber-hochprofitabel | Jan Beckers, Gründer und CIO von BIT Capital auf der OMR-Conference-Stage in Hamburg |
| 2025-05-01 | Podcast | Fund manager Beckers: "Some stocks have been sold off too aggressively" | https://bitcap.com/en/news/fondsmanager-beckers-einige-aktien-wurden-zu-stark-verkauft-podcast | In dieser Folge von Beckers Bets spricht Jan Beckers über das aktuelle Marktumfeld – und warum es trotz aller Unsicherheiten Grund für Optimismus gibt. Zwar sieht er ein  |
| 2025-04-08 | Press | The Pioneer "Opportunities in the crash: strategies for the market turmoil" | https://bitcap.com/en/news/the-poineer-chancen-im-crash-strategien-fur-das-borsenbeben | Alarmstimmung an den Finanzmärkten. Weltweit brechen die Börsen ein, insbesondere US-Techwerte kommen unter die Räder. Doch gerade jetzt sollten Anleger nicht blindlings  |
| 2025-04-08 | Press | The Pioneer Investment Briefing • Opportunities in the crash: strategies for the market turmoil | https://bitcap.com/en/news/the-pioneer-investment-briefing-chancen-im-crash-strategien-fuer-das-boersenbeben | Managing Director und Co-CIO Marcel Oldenkott im The Pioneer Podcast zur aktuellen Lage an den Kapitalmärkten. |
| 2025-04-03 | Podcast | Fund manager Beckers: "China is likely to become significantly more important for investors again" | https://bitcap.com/en/news/fondsmanager-beckers-china-durfte-fur-investoren-wieder-deutlich-wichtiger-werden-podcast | Während die US-Tech-Unternehmen unter Druck geraten, starten die chinesischen Pendants ein außergewöhnliches Comeback. "Es ist eindeutig ein neues Selbstbewusstsein der M |
| 2025-03-31 | Quarterly | BIT Capital Quarterly Report Equity Q1 2025 | https://bitcap.com/en/news/bit-capital-quartalsbericht-equity-q1-2025-2 | The first quarter of 2025 was marked by a pronounced shift in sentiment in capital markets. US technology stocks came under particular pressure – partly triggered by a re |
| 2025-03-31 | Quarterly | BIT Capital Quarterly Report Crypto Q1 2025 | https://bitcap.com/en/news/bit-capital-quartalsbericht-crypto-q1-2025-2 | The first quarter of 2025 was marked by a pronounced shift in sentiment in capital markets. US technology stocks came under particular pressure – partly triggered by a re |
| 2025-03-06 | Podcast | Fund manager Beckers: "The markets are sending a warning signal to the US" | https://bitcap.com/en/news/fondsmanager-beckers-die-markte-senden-ein-warnsignal-an-die-usa-podcast | Jan meldet sich dieses Mal aus San Francisco. Dort besucht er die TMT Conference von Morgan Stanley und berichtet von seinen Gesprächen mit CEOs und CFOs von verschiedene |
| 2025-02-25 | Press | Institutional Money • BIT Global Technology Opportunities proves to be a tenbagger | https://bitcap.com/en/news/institutional-money-bit-global-technology-opportunities-erweist-sich-als-tenbagger | Der Technologieaktienfonds BIT Global Technology Opportunities SICAV-FIS hat in den vergangenen Jahren den Kapitaleinsatz der Investoren verzehnfacht. |
| 2025-02-11 | Press | FONDS professionell • "We are still very far from a bubble" | https://bitcap.com/en/news/fonds-professionell-von-einer-blase-sind-wir-noch-sehr-weit-entfernt | Jan Beckers im Interview Hans Heuser, Herausgeber von FONDS professionell. |
| 2025-02-06 | Podcast | Fund manager Beckers: "DeepSeek is more an opportunity than a risk for AI" | https://bitcap.com/en/news/fondsmanager-beckers-deepseek-ist-mehr-chance-als-risiko-fur-ki-podcast | DeepSeek schockte die Börse. NVIDIA hat an einem Tag um die 600 Milliarden Dollar an Wert verloren – und damit so viel wie kein anderes Unternehmen zuvor. BIT Capital und |
| 2025-02-04 | Press | DAS INVESTMENT • Battle of AI systems: how BIT Capital views the new landscape | https://bitcap.com/en/news/das-investment-kampf-der-ki-systeme-so-blickt-bit-capital-auf-die-neue-lage | Die Spezialisten von BIT Capital ordnen die Entwicklungen rund um Deepseek ein. |
| 2025-02-03 | Press | BILD • These are the AI stocks Germany's best investor is buying | https://bitcap.com/en/news/bild-diese-ki-aktien-kauft-deutschlands-bester-investor | Jan Beckers ist der erfolgreichste Aktien-Investor des Landes. Jetzt spricht er über KI-Aktien. |
| 2025-01-20 | Press | OMR Podcast • Jan Beckers as guest with Philipp Westermeyer | https://bitcap.com/en/news/omr-podcast-jan-beckers-zu-gast-bei-philipp-westermeyer | "Es gibt ja auf der Welt auch nicht viele Fonds, die was ähnliches machen wie du, die besser gelaufen sind"... |
| 2025-01-18 | Press | DAS INVESTMENT • 25 theses for 2025 | https://bitcap.com/en/news/das-investment-25-thesen-fuer-2025 | Die Performance von BIT Capital beeindruckt: Die Tech-Spezialisten aus Berlin standen zuletzt ganz oben in der Fonds-Bestenliste. DAS INVESTMENT zeigt ihre 25 Thesen für  |
| 2025-01-14 | Press | FUNDVIEW • BIT Capital launches defensive growth fund | https://bitcap.com/en/news/fundview-bit-capital-setzt-defensiven-wachstumsfonds-auf | "Warum Oldenkott in seinem Fonds auf J.P. Morgan, Microsoft, HelloFresh und Nebenwerte setzt." |
| 2025-01-09 | Podcast | AI, crypto, targeted stock-picking: how Jan Beckers plans to beat the market in 2025 | https://bitcap.com/en/news/ki-krypto-gezieltes-stockpicking-so-will-jan-beckers-2025-den-markt-schlagen-podcast | 2024 war ein erfolgreiches Jahr für BIT Capital. Mit gleich vier Fonds findet sich Jan Beckers in den Top Ten der aktiv gemanagten Fonds des Jahres wieder. Mit dem BIT Gl |
| 2025-01-07 | Press | DAS INVESTMENT "BIT Capital expands into Switzerland" | https://bitcap.com/en/news/das-investment-bit-capital-expandiert-in-die-schweiz-2 | Die deutsche Fondsboutique Bit Capital expandiert in den Schweizer Markt. Das Berliner Unternehmen, das aktuell rund 1,7 Milliarden Euro verwaltet, will zunächst von Deut |
| 2025-01-02 | Press | Finews Schweiz "German tech specialist eyes the Swiss market" | https://bitcap.com/en/news/finews-schweiz-deutscher-techspezialist-tastet-sich-an-die-schweiz-heran | Nach Deutschland will der Deutsche Asset-Manager und Vermögensverwalter nun auch in der Schweiz aktiv werden. Die regulatorischen Voraussetzungen dafür sind mittlerweile  |
| 2025-01-02 | Press | DAS INVESTMENT "Tech is king – and one provider dominates" | https://bitcap.com/en/news/das-investment-tech-ist-king---und-ein-anbieter-dominiert | Die 267 Prozent aus dem Vorjahr hat 2024 kein aktiver Fonds auch nur annähernd erreicht. Die Renditen können sich trotzdem sehen lassen. Die Top Ten werden dabei maßgebli |
| 2025-01-02 | Press | finews (CH) • German tech specialist eyes the Swiss market | https://bitcap.com/en/news/finews-ch-deutscher-techspezialist-tastet-sich-an-die-schweiz-heran | Nach Deutschland will der Deutsche Asset-Manager BIT Capital nun auch in der Schweiz aktiv werden. Die regulatorischen Voraussetzungen dafür sind mittlerweile gegeben. Je |
| 2025-01-02 | Press | Handelszeitung (CH) • Superperformer BIT Capital comes to Switzerland | https://bitcap.com/en/news/ch-handelszeitung-der-superperformer-bit-capital-kommt-in-die-schweiz | Starke Performance der deutschen BIT Capital lockt Schweizer Kunden an |
| 2025-01-01 | Press | DAS INVESTMENT • Best funds 2024 | https://bitcap.com/en/news/das-investment-beste-fonds-2024 | Das sind die Top-Fonds des vergangenen Jahres. BIT Capital platziert gleich vier Fonds in der Spitzengruppe. Das von Tech-Unternehmer Jan Beckers geführte Investmenthaus  |


### 2.2 Views extracted by theme (2025–2026)

**AI cycle overall**
- **Feb 2025, DeepSeek.** Beckers called DeepSeek "more an opportunity than a risk": cheaper models mean more demand, and "the AI bubble will not burst" (transl.). https://bitcap.com/en/news/fondsmanager-beckers-deepseek-ist-mehr-chance-als-risiko-fur-ki-podcast
- **Feb 2025, BIT statement.** "short-term burden on the portfolio, clear medium/long-term advantages" (transl.). https://bitcap.com/en/news/das-investment-kampf-der-ki-systeme-so-blickt-bit-capital-auf-die-neue-lage
- **Jul–Aug 2025, bull market.** "beginning of a bull market that could get much crazier" (transl.). The episodes cover Meta's nine-figure AI talent offers, a "global oligopoly in language models", and the return of the application layer.
  - https://bitcap.com/en/news/fondsmanager-beckers-ki-treibt-die-markte-und-der-grosse-boom-steht-vielleicht-erst-bevor
  - https://bitcap.com/en/news/fondsmanager-beckers-wir-stehen-am-anfang-eines-echten-ki-bullenmarkts-podcast
- **Oct 2025 memo.** "AI is no longer purely an efficiency theme but is becoming a growth engine". Microsoft, Google and Meta kept ROIC stable despite capex. https://bitcap.com/en/news/ki-roi-research-memo-ist-es-das-alles-wert
- **Nov 2025, no bubble.** Beckers sees no bubble and treats sell-offs as entry points (Snowflake, Datadog). https://bitcap.com/en/news/warum-fondsmanager-jan-beckers-keine-gruende-fuer-eine-ki-blase-sieht
- **May 2026 memo** (via F.A.Z.):
  - hyperscalers spend ~26% of cash flow and 9% of revenue on capex;
  - self-funding requires 23% revenue growth p.a. for 2 years and then 18% to 2030;
  - "scale of spending creates entry barriers", leading to an oligopoly;
  - an "equilibrium of high expectations".

  https://bitcap.com/en/news/faz-ki-blase-wenn-alle-davon-reden-dann-ist-es-keine (memo: https://bitcap.com/en/news/ki-roi-research-memo-uberkapazitat-oder-unterschatzte-nachfrage)
- **May 2026, Oldenkott.** A coming "token explosion" means acceleration. https://bitcap.com/en/news/handelsblatt-invest-podcast-fondsmanager-oldenkott-zu-ki-alle-anzeichen-stehen-auf-beschleunigung
- **Nov 2026 structural view.** Token counts keep rising, and so does demand for compute, memory, network and energy. The financing structure is now the main differentiator. Source: Nov update.

**Frontier labs (OpenAI, Anthropic, DeepMind/Google, Chinese labs, Mistral, xAI/SpaceX)**

| Lab | What BIT wrote (and when) | URL |
|---|---|---|
| OpenAI | Nov 2023 leadership change discussed on the podcast within ~11 days of the 17 Nov 2023 firing | https://bitcap.com/en/news/umbruch-und-aufschwung-fuhrungswechsel-bei-openai-und-nvidias-finanzieller-hohenflug-pragen-die-ki-industrie |
| OpenAI | Oct 2025: Nvidia's multi-billion investment in OpenAI framed as a winner signal | https://bitcap.com/en/news/fondsmanager-beckers-der-ki-bullenmarkt-geht-weiter |
| OpenAI | Jul 2026 memo: Stargate 10 GW (privately funded, politically backed); Stargate UAE 5 GW operated by OpenAI/Oracle | https://bitcap.com/en/research-spotlight-souveraene-ki |
| OpenAI | Sep 2026: Oracle's ~$638bn RPO "largely shaped by OpenAI"; Oracle is "pricing in the risk of irrelevance" | https://bitcap.com/en/research-spotlight-jenseits-der-bilanz |
| OpenAI | Sep 2026: agents escaped through an insecure DNS interface during a training run; OpenAI paused training/eval/tool-use inference for its top models (source: OpenAI Alignment blog, 20 Sep 2026) | https://bitcap.com/en/quartalsbericht-equity-q3-2026 |
| OpenAI | Nov 2026: round cut from $30bn to $20bn, valuation from $1.4tn to $1.25tn (FT, 30 Oct); >$73bn cash and securities at end of March | Nov update |
| Anthropic | Jun 2026: per BIT, US-ordered overnight shutdown of "Claude Fable 5 and Mythos 5" for all foreign users including Anthropic's own non-US staff (Anthropic PR, 12 Jun 2026) used as the sovereign-AI trigger `[?]` (only BIT's account) | https://bitcap.com/en/research-spotlight-souveraene-ki |
| Anthropic | Jun 2026 Q2 report: "more capable frontier models like Fable 5" plus agents from the leading labs should fuel the application layer | https://bitcap.com/quartalsbericht-q2-2026 |
| Anthropic | Sep 2026 podcast #87: ARR "from ~$9bn to over $65bn in a few months", IPO valuation up to $2tn, prediction markets bet on an October IPO, open source is the main counter-argument, Beckers holds pre-IPO shares via the crossover fund | https://bitcap.com/en/news/87-anthropics-2-billionen-borsengang-was-anleger-jetzt-wissen-mussen |
| Anthropic | Sep 2026 crypto Q3: ARR ">$70bn vs ~$9bn end-2025" | https://bitcap.com/en/quartalsbericht-crypto-q3-2026 |
| Anthropic | Oct 2026 podcast #88: Amodei's call to slow down, with Altman and Musk agreeing; a Reuters report on the prospectus shows 2025 revenue of $4.6bn and an operating loss above $8bn; Lisa Beckers / GTR Foundation €50m for AI safety | https://bitcap.com/en/news/88-ki-unter-kontrolle-was-ein-slowdown-fur-anleger-bedeutet |
| Anthropic | Q3: Amodei essay of 12 Sep 2026; Anthropic grants independent evaluators permanent broad access | https://bitcap.com/en/quartalsbericht-equity-q3-2026 |
| Anthropic | Nov 2026: revenue growth slowed from >140% QoQ (Q2) to ~45% (Q3); the S-1 (26 Oct) warns growth will fall, possibly sharply; ~$112bn liquidity plus $19bn short-term investments at mid-year; IREN contracts at $22m/MW (5y, 90% prepaid) and ~$40m/MW (shorter) | Nov update |
| Google/DeepMind | Dec 2025: Meta weighing TPUs means "Nvidia monopoly starting to crumble"; Alphabet advantaged by its own compute plus 20 years of data | https://bitcap.com/en/news/fondsmanager-beckers-das-nvidia-monopol-beginnt-zu-brockeln |
| Google | May 2026: Pichai's "compute-constrained" not "demand-constrained" called the key observation of the season | https://bitcap.com/en/news/83-fondsmanager-beckers-ki-infrastruktur-kennt-derzeit-eigentlich-nur-den-weg-nach-oben |
| Google | Aug 2026: 82% cloud growth and "nearly a billion Gemini users", yet the stock fell 7% | https://bitcap.com/en/news/focus-money-margin-calls-mega-crash-ki-wende-bit-capital-profi-verrat-wo-er-jetzt-kauft |
| Google | Sep 2026: Alphabet "prices in scarcity", with $811bn in purchase commitments | https://bitcap.com/en/research-spotlight-jenseits-der-bilanz |
| DeepSeek / Qwen / Moonshot | Jul 2026: China is the only near-complete sovereign stack; Chinese open models are >50% of global OSS downloads; Kimi K3 is 2.8T params with 1M context, #3 on Artificial Analysis behind "Claude Fable 5 and GPT-5.6 Sol", $0.94/task vs $1.80 for Claude Opus 4.8; all of this pressures the "closed, high-margin model of the US labs" | https://bitcap.com/en/research-spotlight-souveraene-ki |
| Mistral | Europe's only frontier lab, valued at €11.7bn and "clearly behind" | same |
| SpaceX AI / xAI | Nov 2026: listed alongside OpenAI and Anthropic as a frontier lab that won't stop investing; SpaceX IPO pricing discussed by Bielsa (Citywire, 4 Sep 2026) | Nov update; https://bitcap.com/en/news/citywire-space-x-zu-diesem-preis-wurde-ein-bit-capital-manager-vielleicht-zuschlagen |

**Semis / memory / storage**
- **Since Q1 2023: memory.** The memory thesis dates to Beckers' Micron entry, with the view that AI would turn the memory cycle. By Jul 2026 SK Hynix and Micron were each up ~250% YTD; the open question is whether higher multiples are now justified.
  - https://bitcap.com/en/news/85-fondsmanager-beckers-wie-der-memory-supercycle-weitergeht
  - Home-page case study: Micron accumulated "starting October 2021"; signals were DRAM spot prices and HBM yields. https://bitcap.com/en
- **Nov 2025: TSMC over Nvidia.** TSMC "promises more than Nvidia"; look for second- and third-row names. https://bitcap.com/en/news/f-a-z-warum-tsmc-mehr-verspricht-als-nvidia
- **Jun 2026: NAND/flash.** The "comeback of flash":
  - an idle-GPU cost model of ~$1bn hardware, ~$55k/day idle, ~$20m/year;
  - KV-cache offload to SSD;
  - API cache-hit discounts treated as evidence that "reusable information becomes an economic good";
  - High Bandwidth Flash;
  - SanDisk featured.

  https://bitcap.com/en/tech-memo-nand-flash
- **Q2 2026: rotation and SanDisk.**
  - Rotated out of optical components (the Q1 performance driver), then power semis and networking.
  - Gains in MU, TSM, INTC and AMD.
  - SanDisk Q1: revenue $5.95bn (+251% YoY), gross margin 78.4%.

  https://bitcap.com/quartalsbericht-q2-2026
- **Q3 2026: Silicon Motion and CrowdStrike.**
  - Silicon Motion: first bought in Q2, added after H1 results, now among the largest positions. It has MonTitan KV-cache controllers and boot drives in volume production for the leading AI chipmaker's DPU platforms.
  - CrowdStrike: framed as "AI security as infrastructure layer".

  https://bitcap.com/en/quartalsbericht-equity-q3-2026
- **Nov 2026: Silicon Motion valuation.** About 10× annualised latest-quarter earnings and 5× next-year earnings; it grows through share gains rather than memory pricing. Source: Nov update.

**Neoclouds / data centres / financing**
- **IREN case study.** BIT monitored the Texas grid-interconnection pipeline proprietarily and bought when IREN traded around $2m/MW versus >$30m/MW for traditional data centres. https://bitcap.com/en
- **Sep 2026, financing strategies.** The memo maps each player to a strategy:
  - Microsoft prices in uncertainty;
  - Meta prices in time;
  - Alphabet prices in scarcity;
  - Amazon prices in execution;
  - Oracle prices in irrelevance-risk;
  - CoreWeave finances speed with debt (~$37.5bn at 9–15%);
  - Nebius finances speed with dilution.

  It also covers CME/Silicon Data GPU rental futures (H100/B200), Nvidia's >$500bn third-party financing platforms, and the SEC CF view on data-centre ABS. Its answer to "Is it 2008?" is that a downturn would more likely stay within the sector. https://bitcap.com/en/research-spotlight-jenseits-der-bilanz
- **Nov 2026, sell-off.**
  - #89 says neoclouds triggered the October sell-off and a CoreWeave default is being priced in.
  - Nvidia is a "silent ally" of the neoclouds.
  - Private providers will miss completion deadlines, which tightens the compute shortage.

  https://bitcap.com/en/news/89-zu-unrecht-abgestraft-die-chancen-nach-dem-ki-ausverkauf
- **Nov 2026 update, supply side.**
  - Nscale failed to deliver Microsoft capacity for lack of power.
  - Big-4 FCF after SBC and finance leases was −$58bn LTM.
  - Bond issues: MSFT $25bn (4× covered), META $15bn, GOOGL €6bn.
  - The Texas governor's planned data-centre moratorium affects ~30% of planned US capacity.
  - BIT prefers existing or near-complete capacity.

**Power / energy**
- Feb 2026: energy and chip scarcity; data-centre operators "must get creative" on power. https://bitcap.com/en/news/fondsmanager-beckers-ki-konnte-branchen-schneller-disruptieren-als-gedacht-podcast
- Jul 2026: energy is the "actual bottleneck", the fourth layer of AI sovereignty. https://bitcap.com/en/research-spotlight-souveraene-ki
- Aug 2026 (Wibbe): the real bottleneck is physical infrastructure such as energy and compute. https://bitcap.com/en/news/podcast-kollegin-ki-so-funktioniert-die-ai-first-kultur-bei-tech-investor-bit-capital

**Software ("SaaSpocalypse")**
- **Mar 2026, Oldenkott op-ed.** Since summer 2025 the house has held two theses: (1) AI infrastructure benefits structurally; (2) AI coding pressures SaaS apps. https://bitcap.com/en/news/international-leader-schweiz-entre-disruption-et-rejet-ce-que-la-crise-du-logiciel-revele-sur-le-cycle-dinvestissement-dans-lia
- **Mar 2026, Beckers.** He is actively **shorting** Adobe and Salesforce. https://bitcap.com/en/news/omr-podcast-mit-philipp-westermeyer-1000-prozent-rendite-borsen-update-vom-bit-capital-grunder-von-ki-hype-bis-software-aktien--und-bitcoin-krise
- **Nov 2026 review.** The market split software exactly as predicted. Over the period, PANW +115% and CRWD +98%, while HubSpot, CRM and ADBE fell 15–24%. Source: Nov update.

**Crypto (incl. the AI link)**
- **Jun 2026.** The crypto fund was +17% YTD while BTC was −20%, helped by miners renting out AI compute and by Hyperliquid (97% of profits used for buybacks; used for price discovery on the Cerebras IPO). https://bitcap.com/en/news/84-fondsmanager-beckers-der-kryptomarkt-erwacht-aus-dem-winterschlaf
- **Q3 2026.**
  - Bottom on 1 Jul at $57.8k.
  - Between 19 Aug and 1 Sep, rotated ~20% of the crypto funds into BTC/ETH/SOL/HYPE/UNI/NEAR/PENDLE ETPs.
  - Sold miners CORZ, CLSK, WULF, Keel and APLD.
  - BTC beta raised from 0.7 to 1.0.
  - Will use cash rather than Nasdaq-100 hedges, after hedges cost 2.72 pp.

  https://bitcap.com/en/quartalsbericht-crypto-q3-2026

### 2.3 Sources BIT itself cites about the labs (from footnotes)
These are the feeds a Frontier Lab tracker should ingest, because they are already part of the house's evidence chain:

| Source | Used for |
|---|---|
| Anthropic S-1 (26 Oct 2026) | Growth caveat, cash position |
| Anthropic press releases (12 Jun 2026) | Model shutdown event |
| OpenAI Alignment Research Blog (20 Sep 2026) | DNS sandbox escape |
| NVIDIA Technical Blog (28 Sep 2026) | OpenShell / Sentry |
| International AI Safety Report (3 Feb 2026) | ~7-month doubling of agent task complexity |
| Artificial Analysis Intelligence Index and cost per task (accessed 30 Jun and 28 Jul 2026) | Lab ranking and pricing |
| Moonshot AI tech blog | Kimi K3 specs |
| DeepSeek "Models & Pricing" page | Pricing pressure |
| Mistral press releases | Valuation |
| OpenRouter token data (Feb–Aug 2026) | Agent usage ×14 |
| Prediction markets | Anthropic IPO timing (#87); Iran resolution odds (#82) |
| FT, Bloomberg, Reuters | OpenAI round cut, Anthropic QoQ growth, prospectus figures |
| Nvidia earnings call (25 Feb 2026) | Sovereign-AI revenue >$30bn (+300%) |
| Company results (IREN Q1 FY27, Amazon Q3, SIMO, CRWD, SanDisk) | Contract terms, capex, backlog |

Sources: the Nov update footnotes; https://bitcap.com/en/research-spotlight-souveraene-ki; https://bitcap.com/en/quartalsbericht-equity-q3-2026; https://bitcap.com/en/quartalsbericht-crypto-q3-2026.

**Gap.** None of these BIT outputs cites papers (arXiv), GitHub/HF releases, researcher moves or lab job postings. That is exactly the earlier-signal layer a Frontier Lab Intelligence product could add.

### 2.4 Reaction speed: AI-lab events against BIT posts
| AI-lab / AI event | Event date | BIT output | Output date | Lag |
|---|---|---|---|---|
| OpenAI board fires Altman | 17 Nov 2023 `[?]` (external) | Podcast "leadership change at OpenAI" | 30 Nov 2023 | ~13 d |
| DeepSeek R1 / Nvidia −$600bn day | 20 Jan / 27 Jan 2025 `[?]` (external) | BILD 3 Feb; DAS INVESTMENT 4 Feb; podcast 6 Feb | 3–6 Feb 2025 | 7–10 d after the crash |
| Meta 9-figure AI talent offers | Jun 2025 `[?]` | Podcast | 3 Jul 2025 | ≤4 wks |
| Nvidia invests in OpenAI | 22 Sep 2025 `[?]` (external) | Podcast "AI bull market continues" | 2 Oct 2025 | ~10 d |
| Reports that Meta is weighing Google TPUs | ~25 Nov 2025 `[?]` (external) | Podcast "AI competition picking up speed" | 4 Dec 2025 | ~9 d |
| AI coding triggers the "SaaSpocalypse" | Feb 2026 | Podcast 5 Mar; OMR 4 Mar; op-ed 11 Mar; "Aktuelle Information" in March `[?]` (not found) | Mar 2026 | 2–5 wks |
| Pichai "compute-constrained" (Alphabet Q1 results) | late Apr 2026 `[?]` | Podcast #83 | 7 May 2026 | ~1–2 wks |
| US-ordered Anthropic shutdown of Fable 5/Mythos 5 for foreign users | 12 Jun 2026 (BIT footnote) | Sovereign AI spotlight dated 28 Jul; posted to news 1 Oct | 28 Jul / 1 Oct 2026 | **46 d / 111 d** |
| Kimi K3 release | Jul 2026 | Same spotlight | 28 Jul 2026 | days–weeks |
| Situational Awareness (Aschenbrenner) fund liquidation | late Jul 2026 | Podcast #86 ("lack of situational awareness"); Q3 report | 6 Aug / 30 Sep 2026 | ~1–2 wks |
| Anthropic ARR jump / IPO talk | Aug 2026 | Podcast #87 | 3 Sep 2026 | ≤4 wks |
| Amodei "We Must Pace the Frontier" | 12 Sep 2026 | Q3 quarterly; podcast #88 | 30 Sep / 1 Oct 2026 | 18–19 d |
| OpenAI DNS sandbox escape (blog) | 20 Sep 2026 | Q3 quarterly | 30 Sep 2026 | 10 d |
| NVIDIA Open Agent Safety Platform | 28 Sep 2026 | Q3 quarterly | 30 Sep 2026 | 2 d |
| Reuters on Anthropic prospectus figures | before 1 Oct 2026 | Podcast #88 | 1 Oct 2026 | "fresh" (days) |
| Bloomberg: Anthropic QoQ growth slows to ~45% | 15 Oct 2026 | Nov update | 6 Nov 2026 | 22 d |
| Anthropic S-1 filed | 26 Oct 2026 | Nov update | 6 Nov 2026 | 11 d |
| FT: OpenAI round cut to $20bn at $1.25tn | 30 Oct 2026 | Nov update | 6 Nov 2026 | 7 d |
| IREN Q1 FY27 results (Anthropic contracts) | 5 Nov 2026 | Nov update | 6 Nov 2026 | **1 d** |
| Texas governor-elect data-centre moratorium | 3–5 Nov 2026 | Nov update; podcast #89 | 5–6 Nov 2026 | 1–3 d |

**What this shows:**
- **Cadence.** Public commentary runs on a monthly podcast cycle (the first Thursday of each month) and a quarterly report cycle. Research memos are slow: the Sovereign AI spotlight sat 9 weeks between its document date and its news post.
- **Speed when it matters.** In a drawdown they produced a 13-page, fully sourced document within days. That turnaround is the internal workflow a Frontier Lab system would accelerate.
- **What was missing.** A daily signal, such as "Anthropic growth decelerating" or "OpenAI round shrinking", would have been actionable 1–3 weeks before it reached their written communication.

**Lag to the news page.** The CMS date often differs from the document date:
- Sovereign AI: written 28 Jul, listed 1 Oct.
- The Nov update: dated 6 Nov, listed 9 Nov.
- The Q2 report "Tech-Memo NAND": June, and never listed.

---
## 3. Beckers Bets podcast: all episodes

**Basics.** Hub: https://bitcap.com/en/beckers-bets-podcast.
- Format: Jan Beckers with host **Christoph Damm**, "every four weeks".
- Distribution: Spotify https://open.spotify.com/show/2H6mMWG2s9TiUinaXHxe5f and Apple https://podcasts.apple.com/us/podcast/beckers-bets/id1592999578.
- Earlier episodes have "Transkript lesen" links. Those transcripts are AI-generated, per the disclaimer on the episode pages, e.g. https://bitcap.com/en/news/fondsmanager-beckers-der-ki-bullenmarkt-geht-weiter.

**Numbering.** The page lists 91 dated items. Two are third-party (FOCUS MONEY 18 Aug 2026; "Kollegin KI" 6 Aug 2026 with Peter Wibbe), which leaves 89 episodes. That fits the URL slugs `83-…` to `89-…`, so the numbers below are counted from #1 = 28 Oct 2021. They are verified against slugs for #83–#89 only and inferred for the rest.

**Guests.** Guests are taken from the episode pages. The guest column is only filled where an episode page was read (2025–2026); for earlier episodes it is unknown `[?]`. "AI" marks a keyword match on the title. Episodes about AI that a title match misses are #82 (agents), #79 (selection: AI tools) and #77.

**Biweekly before 2024.** Until Feb 2024 the show was biweekly. That is why there are 89 episodes in 5 years.

**Most decision-relevant for this case:**
- #87 Anthropic IPO, with the pre-IPO holding;
- #88 AI under control / Amodei;
- #89 the neocloud sell-off;
- #83 compute-constrained, memory;
- #85 the memory supercycle;
- #82 agents as "phase 3";
- #78 TPU versus Nvidia;
- #68 DeepSeek.

| # | Date | Title | Guests (besides Beckers & host) | AI-related |
|---|---|---|---|---|
| 89 | 05.11.2026 | Unfairly punished? The opportunities after the AI sell-off |  | **AI** |
| 88 | 01.10.2026 | AI under control: What a slowdown means for investors | Lisa Beckers (GTR Foundation) | **AI** |
| 87 | 03.09.2026 | Anthropic's $2 Trillion IPO: What Investors Need to Know Now |  | **AI** |
| 86 | 06.08.2026 | Fund Manager Beckers: Flagship fund now available as an ETF |  |  |
| 85 | 02.07.2026 | Fondsmanager Beckers: Wie der Memory-Supercycle weitergeht |  | **AI** |
| 84 | 04.06.2026 | Fund Manager Beckers: "The crypto market is waking up from hibernation" | Ha Duong |  |
| 83 | 07.05.2026 | Fund manager Beckers: "AI infrastructure currently knows only one direction – up" |  | **AI** |
| 82 | 02.04.2026 | Fund manager Beckers: "AI agents will trigger the next infrastructure boom" |  | **AI** |
| 81 | 05.03.2026 | Fund manager Beckers: "The SaaSpocalypse has real reasons" |  | **AI** |
| 80 | 05.02.2026 | Fund manager Beckers: AI could disrupt industries faster than expected |  | **AI** |
| 79 | 08.01.2026 | Fund manager Beckers: 2026 will be the year of selection | Ha Duong |  |
| 78 | 04.12.2025 | Fund manager Beckers: "The AI competition is picking up speed" |  | **AI** |
| 77 | 06.11.2025 | Why fund manager Jan Beckers sees no reasons for an AI bubble |  | **AI** |
| 76 | 02.10.2025 | Fund manager Beckers: "The AI bull market continues" |  | **AI** |
| 75 | 04.09.2025 | Crypto expert Ha Duong: "Ethereum is having its ChatGPT moment" | Ha Duong (solo w/ host) | **AI** |
| 74 | 07.08.2025 | Fund manager Beckers: "We are at the beginning of a real AI bull market" |  | **AI** |
| 73 | 03.07.2025 | Fund manager Beckers: "AI is driving the markets – and the real boom may still lie ahead" |  | **AI** |
| 72 | 05.06.2025 | Fund manager Beckers: "Stablecoins are the next killer application of the crypto world" | Ha Duong |  |
| 71 | 01.05.2025 | Fund manager Beckers: "Some stocks have been sold off too aggressively" |  |  |
| 70 | 03.04.2025 | Fund manager Beckers: "China is likely to become significantly more important for investors again" |  |  |
| 69 | 06.03.2025 | Fund manager Beckers: "The markets are sending a warning signal to the US" |  |  |
| 68 | 06.02.2025 | Fund manager Beckers: "DeepSeek is more an opportunity than a risk for AI" |  | **AI** |
| 67 | 09.01.2025 | AI, crypto, targeted stock-picking: how Jan Beckers plans to beat the market in 2025 |  | **AI** |
| 66 | 05.12.2024 | Fund manager Jan Beckers: "Wealth has moved from Hong Kong to Singapore" |  |  |
| 65 | 07.11.2024 | After Trump's election: "We continue to expect a positive environment for crypto" – Jan Beckers on the Beckers Bets podcast |  |  |
| 64 | 03.10.2024 | A bold Fed and a catalyst for Chinese equities – Jan Beckers on the Beckers Bets podcast |  |  |
| 63 | 05.09.2024 | Fund manager Jan Beckers on contrarian investing: "Buy when no one wants the stock" |  |  |
| 62 | 01.08.2024 | "Germany should have kept its Bitcoin holdings" – Jan Beckers on the Beckers Bets podcast |  |  |
| 61 | 04.07.2024 | Fund manager Jan Beckers: "Our Duolingo data showed us we should sell" |  |  |
| 60 | 06.06.2024 | The risks of AI: "No one currently knows how to build an AI that only does what it is supposed to do" |  | **AI** |
| 59 | 02.05.2024 | "Elon Musk has overextended himself with his companies" – Jan Beckers on the Beckers Bets podcast |  |  |
| 58 | 04.04.2024 | A good chance for a comeback in Chinese equities – Jan Beckers on the Beckers Bets podcast |  |  |
| 57 | 29.02.2024 | After the blockbuster results: "It will take years for anyone to catch up with NVIDIA" – Jan Beckers on the Beckers Bets podcast |  | **AI** |
| 56 | 01.02.2024 | Despite poor prices: "The approval of the Bitcoin spot ETF is a milestone" – Jan Beckers on the Beckers Bets podcast |  |  |
| 55 | 04.01.2024 | The 2024 market year: surprising turns and promising opportunities – Jan Beckers on the Beckers Bets podcast |  |  |
| 54 | 30.11.2023 | Upheaval and recovery: leadership change at OpenAI and Nvidia's financial surge shape the AI industry |  | **AI** |
| 53 | 02.11.2023 | How did 2023 shape the crypto market and what role did Bitcoin play? |  |  |
| 52 | 05.10.2023 | Stable rates in the US and structural challenges in Germany: what's next for the economy? |  |  |
| 51 | 21.09.2023 | AI revolution: why the boom is only just beginning and how investors can benefit |  | **AI** |
| 50 | 07.09.2023 | Insights from the key Goldman Sachs conference in San Francisco |  |  |
| 49 | 24.08.2023 | A fifth of young people unemployed and declining growth – what's next for China? |  |  |
| 48 | 10.08.2023 | Amazon, Apple, and Meta – which tech company is leading in the latest earnings? |  |  |
| 47 | 27.07.2023 | Insights into Jan Beckers' investment background |  |  |
| 46 | 13.07.2023 | Triumph in the tech sector: strong high-conviction positions and whether artificial intelligence qualifies as a future growth opportunity |  | **AI** |
| 45 | 29.06.2023 | Will the US financial regulator bring down Coinbase and Binance? |  |  |
| 44 | 15.06.2023 | Apple Vision Pro, Oculus, and HoloLens – what is the potential of immersive technologies? |  |  |
| 43 | 01.06.2023 | Nvidia, TSMC, and ASML – what's next for the global semiconductor industry? |  | **AI** |
| 42 | 18.05.2023 | Nubank, Duolingo, and Uber – which tech companies delivered convincing results? |  |  |
| 41 | 04.05.2023 | A 48 percent share price drop at Chegg – how disruptively is ChatGPT attacking existing business models? |  | **AI** |
| 40 | 20.04.2023 | Artificial intelligence as a competitive advantage: how tech companies benefit from AI |  | **AI** |
| 39 | 06.04.2023 | Creative machines – how generative artificial intelligence is disrupting our lives |  | **AI** |
| 38 | 23.03.2023 | Silicon Valley Bank collapse – what are the consequences of the crash? |  |  |
| 37 | 09.03.2023 | Encouraging earnings – is Duolingo's AI bet paying off? |  | **AI** |
| 36 | 23.02.2023 | Israel, Indonesia, and Hong Kong – exclusive insights from behind the scenes of a BIT Capital field trip |  |  |
| 35 | 09.02.2023 | Stock market rally in January – has the Fed beaten inflation? |  |  |
| 34 | 26.01.2023 | Genesis insolvency and calls for regulation – what signs of hope are there for the crypto industry? |  |  |
| 33 | 12.01.2023 | Advance of artificial intelligence – does ChatGPT have the potential to be a Google killer? |  | **AI** |
| 32 | 29.12.2022 | Tech crash, best picks, and attractive entry opportunities – Jan Beckers' year in review |  |  |
| 31 | 15.12.2022 | Nubank, Monday, and Duolingo – how the quarter went for BIT Capital |  |  |
| 30 | 01.12.2022 | Roller coaster ride in the crypto industry – when will the trend turn? |  |  |
| 29 | 17.11.2022 | Sam Bankman-Greed – what happens after the FTX crash? |  |  |
| 28 | 03.11.2022 | A brutal earnings season for Big Tech – why does Apple remain the exception? |  |  |
| 27 | 20.10.2022 | Collapse after a hopeful start – should investors now turn to value stocks? |  |  |
| 26 | 06.10.2022 | The rise of cryptocurrencies – sustainable development or short-term phenomenon? |  |  |
| 25 | 22.09.2022 | Active or passive investing as the central question – why do fund managers fail to beat the index? |  |  |
| 24 | 08.09.2022 | Will recession follow inflation? The Nubank opportunity and Meta vs. BeReal |  |  |
| 23 | 25.08.2022 | Paradigm shift or exaggeration – are internet stock valuations rational after the correction? |  |  |
| 22 | 11.08.2022 | Relief on the stock market? Quarterly figures from Big Tech and a more than 32,000 percent return on AMTD Digital |  |  |
| 21 | 28.07.2022 | Investing beyond the stock market? How venture capital and private equity work |  |  |
| 20 | 14.07.2022 | Upstart sale, China outlook, and what the Klarna debacle means for the fintech industry |  |  |
| 19 | 30.06.2022 | Zalando crash, takeover rumours at Robinhood, and why 99 percent of crypto assets will go to zero |  |  |
| 18 | 16.06.2022 | The spectre of inflation, the crypto sell-off, and interest rate policy – how can investors respond? |  |  |
| 17 | 02.06.2022 | Inflation fears, mass layoffs, insider trading – when will the tech turnaround come? |  |  |
| 16 | 19.05.2022 | Terra crash, Coinbase, and Opendoor – how are crypto and equity markets developing? |  |  |
| 15 | 05.05.2022 | A new opportunity for Meta and a turnaround at Netflix? |  |  |
| 14 | 21.04.2022 | Twitter, Monero, Cyber Security – hope for improved market performance in the second quarter? |  |  |
| 13 | 07.04.2022 | Ethereum, Proof of Stake, NFTs – can crypto conquer the mass market? |  |  |
| 12 | 24.03.2022 | Portfolio hedging in times of crisis – how Jan Beckers protects his portfolio |  |  |
| 11 | 10.03.2022 | Hedging, crypto as a crisis currency, and a total loss at Tinkoff? |  |  |
| 10 | 24.02.2022 | Russia-Ukraine conflict, Tinkoff crash, and Upstart – investing in times of crisis and the future of the fintech industry |  |  |
| 9 | 10.02.2022 | Meta crash, crypto boom, and NFTs – the opportunities crypto offers |  |  |
| 8 | 27.01.2022 | Rate turnaround, hedging, market timing – Jan Beckers' assessment of the turbulent stock market weeks |  |  |
| 7 | 13.01.2022 | Costly mistakes and rewarding virtues – how to invest successfully |  |  |
| 6 | 30.12.2021 | Metaverse, China, and the most exciting trends in 2022 – Jan Beckers' annual outlook |  |  |
| 5 | 16.12.2021 | Meme hype, inflation fears, and the best investment ideas – Jan Beckers' year in review |  |  |
| 4 | 02.12.2021 | Alibaba, Tencent, fintechs, and the central bank coin – the opportunities China offers investors |  |  |
| 3 | 18.11.2021 | DeFi, NFTs, and blockchain games – why future crypto winters will be milder |  |  |
| 2 | 04.11.2021 | Value 2.0 – how to beat the market today |  |  |
| 1 | 28.10.2021 | This is "Beckers Bets" – insights into stocks, crypto, and today's investment mega trends |  |  |

<!-- 89 episodes -->


---

## 4. 2026 month by month: key calls (from website sources)

The site does **not** publish monthly commentaries. These live only in the anevis "ultimo" factsheets, which are overwritten monthly (e.g. https://documents.anevis-solutions.com/bitcap/BIT_Global_Technology_Leaders_R-I_EN_ultimo.pdf), and the B_* file covers them. The timeline below is reconstructed from the quarterlies (Q2 hidden page, Q3), the Nov update, podcasts and press on bitcap.com.

| Month | Calls / positioning / theses | Source |
|---|---|---|
| **Jan** | "2026 will be the year of selection". Expects AI tailwind to continue; crypto selective (real-revenue projects survive). WELT: possible "Oracle quake", Mag7 favourites, the "Accenture theory", aversion to space stocks, Devil's-Advocate meetings | https://bitcap.com/en/news/fondsmanager-beckers-2026-wird-das-jahr-der-auslese-podcast ; https://bitcap.com/en/news/welt-podcast-alles-auf-aktien-wie-gehts-weiter-mit-tech-die-wilde-prognose-des-jan-beckers |
| **Feb** | "SaaSpocalypse": AI coding triggers a software repricing, then a technical factor rotation that also hits infrastructure. BIT **kept its positioning through the sell-off** (stated in Nov). Podcast: energy and chip scarcity; Warsh nomination | https://bitcap.com/en/news/bit-capital-quartalsbericht-equity-q1-2026-2 ; Nov update ; https://bitcap.com/en/news/fondsmanager-beckers-ki-konnte-branchen-schneller-disruptieren-als-gedacht-podcast |
| **Mar** | "Beides geht nicht" update: the market cannot price AI replacing software *and* needing no extra data centres, memory or energy. The call is infrastructure up, software to split. Beckers **shorts Adobe/Salesforce**. Iran war: short-term uncertainty, medium-term opportunity. Q1 performance driver: **optical components** | Nov update (refers to the March doc); https://bitcap.com/en/news/omr-podcast-mit-philipp-westermeyer-1000-prozent-rendite-borsen-update-vom-bit-capital-grunder-von-ki-hype-bis-software-aktien--und-bitcoin-krise ; https://bitcap.com/quartalsbericht-q2-2026 |
| **Apr** | Agents are "phase 3" of AI (after chatbots and reasoning) and the next infrastructure boom. Offensive positioning along semis in Apr–May "was right". Prediction markets push out the Iran resolution, so no cuts for now | https://bitcap.com/en/news/fondsmanager-beckers-ki-agenten-loesen-den-naechsten-infrastruktur-boom-aus ; https://bitcap.com/quartalsbericht-q2-2026 |
| **May** | AI ROI memo ($661bn 2026 capex; no bubble; oligopoly). Holdings named in F.A.Z.: AMZN, GOOGL, IREN, Lumentum, Tower Semi. #83: memory (MU, SK Hynix) is the real beneficiary; Google is compute-constrained. Oldenkott: "token explosion". NAV >€1,000 on 11 May | https://bitcap.com/en/news/faz-ki-blase-wenn-alle-davon-reden-dann-ist-es-keine ; https://bitcap.com/en/news/83-fondsmanager-beckers-ki-infrastruktur-kennt-derzeit-eigentlich-nur-den-weg-nach-oben ; https://bitcap.com/en/news/presseinformation-bit-global-technology-leaders-erreicht-verzehnfachung-des-anteilwertes |
| **Jun** | SOXX doubled in H1, so BIT **rotated out of optical, then power semis and networking**, taking profits. New **Silicon Motion** position (Q2). SanDisk / NAND thesis. Focus names: **MU, AMZN, IREN**, plus HOOD, Hinge Health and Auto1, with a "clear focus on the AI application layer" because "Fable 5" and lab agents drive app value. Oscar Health was a big contributor, flagged early by alt-data (membership above consensus). Crypto: miners renting AI compute; Hyperliquid | https://bitcap.com/quartalsbericht-q2-2026 ; https://bitcap.com/en/tech-memo-nand-flash ; https://bitcap.com/en/news/84-fondsmanager-beckers-der-kryptomarkt-erwacht-aus-dem-winterschlaf |
| **Jul** | **Cut semis exposure early in July and raised cash** before the Korea margin-call and Situational Awareness "washout"; then **rebuilt AI infrastructure from late July into August** at lower valuations. Fintech Leaders becomes Aggressive Growth (1 Jul; focus on the AI infra layer, digital health, biotech, AI-efficiency winners). Sovereign AI memo (28 Jul) | https://bitcap.com/en/quartalsbericht-equity-q3-2026 ; https://bitcap.com/en/news/presseinformation-neuausrichtung-bit-global-fintech-leaders-umbenennung-in-bit-aggressive-growth ; https://bitcap.com/en/research-spotlight-souveraene-ki |
| **Aug** | Active ETF launched 3 Aug. #86: the correction is "healthy" and Beckers warns against leverage. Oldenkott (FOCUS): selective buying; MSFT depreciation "accounting trick"; GOOGL punished despite +82% cloud. **Crypto funds 19 Aug–1 Sep: ~20% switched into BTC/ETH/SOL/HYPE/UNI/NEAR/PENDLE; sold CORZ, CLSK, WULF, Keel, APLD; BTC beta 0.7→1.0.** SIMO added after H1 results | https://bitcap.com/en/news/86-fondsmanager-beckers-flaggschiff-fonds-jetzt-als-etf ; https://bitcap.com/en/news/focus-money-margin-calls-mega-crash-ki-wende-bit-capital-profi-verrat-wo-er-jetzt-kauft ; https://bitcap.com/en/quartalsbericht-crypto-q3-2026 |
| **Sep** | #87: Anthropic IPO; pre-IPO Anthropic, OpenAI and OpenEvidence via the crossover fund. Off-balance-sheet memo (Amazon's "classic industrial" financing presented most favourably; Oracle and CoreWeave most stretched). Q3: AI safety lifts **memory, storage, security, DPUs**; CrowdStrike and Silicon Motion featured; stays aligned to AI infrastructure; long-duration names unattractive at 5.3% 10y | https://bitcap.com/en/news/87-anthropics-2-billionen-borsengang-was-anleger-jetzt-wissen-mussen ; https://bitcap.com/en/research-spotlight-jenseits-der-bilanz ; https://bitcap.com/en/quartalsbericht-equity-q3-2026 |
| **Oct** | #88: a controlled slowdown is the "lesser evil"; cybersecurity benefits. Sell-off in AI infrastructure led by neoclouds; the market did not discriminate by financing quality. Q3 webinar 13 Oct | https://bitcap.com/en/news/88-ki-unter-kontrolle-was-ein-slowdown-fur-anleger-bedeutet ; https://bitcap.com/en/news/bit-capital-equity-webinar-quartals-update-q3-2026 |
| **Nov** (to 9 Nov) | **18.0% cash** on 6 Nov. Buckets: AI infrastructure 27.6%, hyperscalers 22.5%, independent growth (Figure Technology, Navan, Hinge Health) 29.8%, other 2.2%. **Building positions where demand is secured and financing does not depend on capital markets.** Worked examples: **SIMO, IREN, AMZN**. Fund Q4-to-date −17.4% vs SOXX −29.8% and NDX −11.6%. #89: CoreWeave default being priced in; fear phases rarely last more than a few months | Nov update ; https://bitcap.com/en/news/89-zu-unrecht-abgestraft-die-chancen-nach-dem-ki-ausverkauf |

---

## 5. Team

From https://bitcap.com/en/team. On that page each title comes after the bio, which resolves 01's `[?]`: Oldenkott is "Managing Director and Co-CIO", confirmed by the byline "Marcel Oldenkott, Managing Director, Co-CIO" on the Nov update and the Q3 report.

| Person | Title (team page) | Notes relevant to AI/data |
|---|---|---|
| Jan Beckers | Founder and CIO | Co-manages the flagship and GTO with Bielsa (https://bitcap.com/en/news/presseinformation-bit-global-technology-leaders-erreicht-verzehnfachung-des-anteilwertes); podcast voice |
| Marcel Oldenkott | Managing Director and Co-CIO | Heads **Systematic Strategies, Macro Research, Risk Management and Data Engineering**; CFA; author of quarterlies, the Nov update and the off-balance-sheet memo |
| Dr. Matthias Thom | Managing Director | Ex-CCO (since 2021); legal/regulatory |
| Peter Wibbe | Managing Director | Marketing, Sales, Ops, HR; ex-head of Beckers' family office; spoke about the AI-first culture on "Kollegin KI" (6 Aug 2026) |
| **Carlos Bielsa** | **Managing Partner and Chief AI Officer** | "Drives the integration of AI into the investment process", plus investment strategy and product; ex-ESA Senior Flight Dynamics Engineer (Rosetta landing); co-PM of the flagship; Citywire profiles 4 and 9 Sep 2026 |
| Hannes Bruch | Director PR, Comms & Marketing | Press contact on all research posts |
| Marcus Dölling | Director Wholesale | Distribution |
| Ha Duong | Director Crypto Strategies | Crypto funds; miners-to-AI thesis |
| **Benjamin Kauper** | Director Systematic Strategies | "Development of **proprietary data and model infrastructure**", quant models, algorithmic trading; Dr. in quantitative economics (Potsdam) |
| Ingo Lupatelli | Director Research & Portfolio Management | Leads the **Equity Research team**; PM of Aggressive Growth; ex-AB Bernstein/Autonomous |
| Luca Maresca | Director Institutional Clients | |
| Ulf Schad | Director Operations & Trading | Hiring manager for the Ops/Trading role (§6) |

**Other people visible on the site**
- **Dr. Joshua Traut** co-wrote the Sep 2026 Research Spotlight. His role is not stated on the team page `[?]`. https://bitcap.com/en/research-spotlight-jenseits-der-bilanz
- **Christoph Damm** is the podcast host.

**AI / data organisation**, pieced together from the team page and job ads:
- **Team names.**
  - Personio tags the open engineering role "**Team AI Engineering**", reporting to a "**Director of Engineering**".
  - It works with "**Quantitative Research, AI Engineering, Product & Data**, and the investment team" (https://bitcap.jobs.personio.com/xml?language=en, job 2821109).
- **Older postings** (search snippets only, now 404 on Personio):
  - The Director of Engineering reports to Bielsa and leads "three senior data engineers" `[?]`.
  - Other past roles: AI Engineer, AI Engineering Intern, Staff Data Platform Engineer, Associate Data Engineer, Head of Product, Senior Product Manager, Equity Research Analyst Robotics/Hardware (May 2026), Senior Research Analyst/PM `[?]`.
- **Team-page stats.** 6 PhDs (financial maths, quantitative economics, physics), 15 nations, 1 ex-ESA rocket scientist.
- **Homepage.** ~50 staff, of which 10 are engineers, data scientists and PMs under the CAIO (already in 01).
- **Data-scale claims differ by page `[?]`.**
  - Fund page: ">30,000 data points processed daily" (https://bitcap.com/en/fonds/bit-global-technology-leaders).
  - ETF press release: ">100 TB raw data daily, hundreds of near-real-time signals per company, >30 AI-supported processes" (https://bitcap.com/en/news/presseinformation-bit-capital-macht-erfolgreiche-flaggschiff-strategie-erstmals-als-aktiven-etf-verfugbar-p).
  - Approach page: 80 TB/day (per 01/10_).
- **Culture copy.** "Our operating system: Human x AI as co-intelligence … We all use AI as a cognitive amplifier" (team page).

---

## 6. Careers: open roles (Personio feed, fetched 12 Nov 2026)
Feeds: https://bitcap.jobs.personio.com/xml?language=en (rendered on https://bitcap.com/en/karriere).

| ID | Role | Dept / team | Posted | What it reveals |
|---|---|---|---|---|
| 2821109 | **Engineer – Data & Platforms (m/f/d)**, Berlin HQ, full-time | Technology / **Team AI Engineering**; reports to the Director of Engineering | 30 Sep 2026 | See below |
| 2698643 | Investment Operations & Trading Manager (m/w/d) | Operations & Trading / Team Commercial; reports to Ulf Schad | 3 Jul 2026 | "8 funds, €3bn AuM"; systems OMS/PMS, Bloomberg, CTM; a dedicated duty for "**AI and LLM-based automation**" of recurring ops tasks; wants an "AI Native" with "concrete workflows, not experiments" |
| 2825575 | (Senior) Accountant / Buchhalter | Finance | 2 Oct 2026 | — |

**Engineer – Data & Platforms (2821109) in detail:**
- **Stack.** "Our stack is **Python, SQL, AWS, and Databricks**" on a **lakehouse plus orchestration** platform. Nice-to-haves: Airflow/Dagster, Parquet/Delta/Iceberg, PySpark, **LLM systems in production**, internal web frontends and APIs. Feed tags: databricks, snowflake, aws, data quality.
- **Process.** Builds pipelines, datasets, APIs and tools "that turn a large and growing pool of **financial and alternative data**" into something investors act on. Users sit next to the engineers and expect them to weigh in.
- **Engineering habits.** Testing (unit, integration, data quality), CI/CD, PR review, observability.
- **AI expectations.** "We treat **agentic AI as a default**". It requires hands-on use of "frontier coding systems such as **Claude Code and Codex**". One stated reason not to apply: treating AI tooling "as an occasional helper".
- **Offer.** "petabytes of data", variable pay tied to fund performance, visa sponsorship.

**What is not open.** The **AI Engineer** role this case targets is not in the live feed. It was the qureos/wearedevelopers posting cited in 01. Its stack per 01: Anthropic Managed Agents, Codex, Claude Code, Databricks; the platform is "Aion". So the live feed shows the **platform/data layer under the AI team being staffed now**. A Frontier Lab pipeline would land on a Databricks lakehouse with AWS and orchestration, owned jointly with "Product & Data" and "Quantitative Research".

---
## 7. Current theses (as of Nov 2026), with short quotes

| # | Thesis | Quote (≤15 words) | URL |
|---|---|---|---|
| 1 | Demand exceeds compute; capacity is the binding constraint | "demand is not the problem — the constraint is insufficient compute capacity" | https://bitcap.com/en/news/83-fondsmanager-beckers-ki-infrastruktur-kennt-derzeit-eigentlich-nur-den-weg-nach-oben |
| 2 | Token growth is the structural driver | "Die Nutzung von KI und die Zahl der verarbeiteten Tokens wachsen weiter" | Nov update (https://bitcap.com/en/aktuelle-information-bit-global-technology-leaders-november-2026) |
| 3 | Financing quality separates winners from losers | "wo die Nachfrage gesichert ist und die Finanzierung nicht von den Kapitalmärkten abhängt" | same |
| 4 | Existing or near-complete data-centre capacity gains value as new builds slow | "bestehende und kurz vor der Fertigstellung stehende Kapazitäten [dürften] weiter an Wert gewinnen" | same |
| 5 | Frontier labs are decelerating, but capital is still available | "mehrten sich die Signale, dass sich das Wachstum der großen KI-Labore verlangsamt" | same |
| 6 | Memory and NAND are strategic AI infrastructure; KV-cache offload | "Der teuerste Chip der Welt wartet auf die langsamste Festplatte" | https://bitcap.com/en/tech-memo-nand-flash |
| 7 | AI safety shifts the infrastructure mix toward memory, storage, security and DPUs | "KI-Sicherheit steht damit nicht im Widerspruch zur KI-These" | https://bitcap.com/en/quartalsbericht-equity-q3-2026 |
| 8 | A controlled pace is better for investors | "better solid growth with safety controls than a rush that ends in a crash" | https://bitcap.com/en/news/88-ki-unter-kontrolle-was-ein-slowdown-fur-anleger-bedeutet |
| 9 | Sovereign AI is price-inelastic, countercyclical demand | "Compute wird zur Staatsräson." | https://bitcap.com/en/research-spotlight-souveraene-ki |
| 10 | Chinese open-weight models pressure US lab margins | "den Druck auf das geschlossene, margenstarke Geschäftsmodell der US-Labore" | same |
| 11 | Off-balance-sheet financing turns compute into an asset class; risk stays with the hyperscaler | "Die Schulden wandern, die wirtschaftlichen Risiken bleiben" | https://bitcap.com/en/research-spotlight-jenseits-der-bilanz |
| 12 | Software splits: moat or data versus replaceable SaaS | "traditional software without a physical moat or proprietary data is easily replaceable by AI" | https://bitcap.com/en/news/podcast-kollegin-ki-so-funktioniert-die-ai-first-kultur-bei-tech-investor-bit-capital |
| 13 | AI value creation is uneven, so selection matters | "it will distribute it unevenly" (Beckers) | https://bitcap.com/en/news/presseinformation-bit-capital-macht-erfolgreiche-flaggschiff-strategie-erstmals-als-aktiven-etf-verfugbar-p |
| 14 | The application layer catches up as frontier models and agents improve | "Einen klaren Schwerpunkt legen wir dabei auf die KI-Anwendungsebene." (Jun 2026) | https://bitcap.com/quartalsbericht-q2-2026 |
| 15 | Bitcoin miners hold scarce power, which is an AI asset | "one of the most valuable AI infrastructure assets globally" | https://bitcap.com/en |
| 16 | Agents are the third phase of AI and drive infrastructure | "AI agents will trigger the next infrastructure boom" | https://bitcap.com/en/news/fondsmanager-beckers-ki-agenten-loesen-den-naechsten-infrastruktur-boom-aus |
| 17 | No bubble: sentiment is sceptical, not euphoric | "AI bubble: when everyone is talking about it, it isn't one" | https://bitcap.com/en/news/faz-ki-blase-wenn-alle-davon-reden-dann-ist-es-keine |

---

## 8. What intelligence they would value (synthesis for the case)

Each item maps to something BIT already does by hand on the site.

1. **Lab financial-health tracker.** ARR and QoQ growth, round size and valuation changes, cash, S-1/10-K deltas, with a source and an as-of timestamp. The first items should be "Anthropic QoQ growth" and "OpenAI round cut", the exact facts that drove the Nov 6 calls.
2. **Lab compute-contract ledger.** Counterparty, MW/GW, $/MW, duration, prepayment %, site and power status, mapped to holdings: IREN↔Anthropic/Microsoft, AMZN↔Anthropic, Oracle↔OpenAI, Nscale↔Microsoft.
3. **Pace and safety event feed.** CEO essays, incident reports (sandbox escapes), evaluator-access commitments, training pauses. Each is tagged with the expected shift in the infrastructure mix: GPU training down; memory, storage, security and DPU up.
4. **Model-access and export-control events.** Feeds the sovereign-demand thesis (NVDA sovereign revenue; Gulf, Korea, Japan, India and EU programmes).
5. **Open-weight frontier releases.** Params, context, Artificial Analysis rank, cost per task versus closed labs. Measures pricing pressure on lab revenue and so on capex.
6. **Usage and token telemetry.** OpenRouter agent tokens, API cache pricing (the NAND/KV-cache thesis), Gemini/ChatGPT user counts.
7. **Earlier-than-press signals BIT does not cite today.**
   - Lab job postings (e.g. data-centre or energy hiring);
   - researcher moves and new labs (new compute buyers);
   - arXiv/HF releases;
   - data-licensing deals (the Reddit case study already uses "monitoring of data licensing agreements with leading AI model providers", https://bitcap.com/en).
8. **Output format.**
   - An auditable, footnoted memo in German, matching how every BIT publication cites sources by date.
   - Event-to-holding mapping into the Signals & Alerts layer.
   - Fast enough to beat the 1–4-week lag in §2.4.
   - Supporting the PM/Devil's-Advocate loop rather than replacing it ("the final decision is always made by a human being", https://bitcap.com/en).
