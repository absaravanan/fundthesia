# Local BIT Capital pilot

The user selected a BIT Capital fund and a local environment. The configured record is **BIT Global Technology Leaders R-I (EUR)**, ISIN **DE000A2N8127**, using BIT Capital's official fund page and its linked factsheet. This is a real fund identity with a dated, explicitly partial disclosure; no investment recommendation is implied by the dataset selection.

- Portfolio: http://127.0.0.1:5186/w/frontier/intel/book?fund=fund%3Abit_global_technology_leaders_r_i
- Private disclosed-holdings review: http://127.0.0.1:5186/w/frontier/intel/reports/ibr_70e0d7e3a62b4085
- Official fund page: https://bitcap.com/en/fonds/bit-global-technology-leaders
- Factsheet linked by that page: https://documents.anevis-solutions.com/bitcap/BIT_Global_Technology_Leaders_R-I_EN_ultimo.pdf
- Administrator security-reference report: https://fondsapi.hansainvest.com/api/fund/DE000A2N8127/document/hjb/de/de

- Additional administrator security-reference report: https://fondswelt.hansainvest.com/uploads/documents/jahresbericht/JB_1806_BIT_Global_Technology_Leaders_2025-12-31.pdf

## Imported scope

The factsheet's positions date is **30 October 2026**. All ten published names were manually matched to security identifiers and USD denomination using official administrator reports dated **30 June 2026** (eight names) and **31 December 2025** (Microsoft and Lumentum). Only the October weights are imported; no older prices, quantities or weights are carried forward.

| Published name | Mapped instrument | Published rounded fund weight |
|---|---|---|
| Amazon | AMZN | 9.4% |
| IREN | IREN | 8.7% |
| Micron | MU | 6.1% |
| Hinge Health | HNGE | 5.2% |
| TSMC | TSM | 4.8% |
| Microsoft | MSFT | 4.8% |
| Navan | NAVN | 4.6% |
| Lumentum | LITE | 4.5% |
| Silicon Motion | SIMO | 4.3% |
| Freeport | FCX | 3.7% |

These rows cover **56.1%** of the fund at the publisher’s rounded precision. The accepted snapshot leaves **43.9%** undisclosed and does not normalize the imported weights. This completes the published top-ten mapping, rather than the full portfolio. No cash balance is inferred from a cash-and-derivatives aggregate; no crypto position is silently treated as equity. Exact NAV, quantities, market values, live prices and reconciled price/FX coverage remain unknown. The UI correctly flags the holdings as older than its seven-day freshness threshold.

The source supplies a date, not an intraday valuation time. The stored midnight timestamp represents that date. Publication time is unknown; source availability begins at retrieval. Original PDF bytes and the administrator report are retained in the local blob store with SHA-256 fingerprints in `BIT_CAPITAL_LOCAL_PILOT.json`, because the public "ultimo" URL can change its contents later. A separate public source/evidence record retains the extracted factsheet and its provenance. No connector or ingestion schedule was enabled.

The default local Portfolio fund was deliberately changed through configuration revision 7, following the user's selection. The separate older development fund/snapshots remain labelled sample data and their saved IDs/reports were not rewritten. The new private brief is a coverage-qualified holdings review; it contains no selected forecasts, investment decisions, live valuation or official performance record.

## Verification and remaining work

Actual API reads verified the accepted partial coverage and non-sample flag; the report passed frozen numeric-provenance verification. Browser inspection verified the selected fund, date/staleness, 56.1%/43.9% coverage and unsupplied position values, plus the private report qualifications. Setup resumed after correcting a fixture lookup of the sample flag; it reused the already accepted snapshot. No unit tests were added or run.

Remaining pilot work includes broader holdings/source coverage, current prices/FX and explicit assumptions/models if required, the remaining local release checks, and the manager's actual workflow/usefulness acceptance. This setup is not a complete or live portfolio feed, production deployment, or performance validation.

## Mapping revision history

The initial eight-position snapshot `psn_887248be3ff74df5` and private report `ibr_691f591311684497` remain unchanged. The completed ten-position snapshot is `psn_0a38c3e2ad21428d`; revised report `ibr_4e1d23fe24e94467` links to its predecessor. API replay at the earlier acceptance still selects the eight-position snapshot. The earlier report fingerprint was checked unchanged. Browser inspection confirmed all ten positions and the previous-report link.

A further report revision `ibr_70e0d7e3a62b4085` uses renderer v8 to state 56.1% known and 43.9% undisclosed directly above the holdings table. Both percentages carry numeric-provenance paths into the frozen snapshot. The prior v7 brief remains readable and unchanged. Browser article inspection and actual Markdown export verified the new coverage text; a complete sample preview separately retained 100% known and explicit 0% undisclosed. Evidence: `INVESTMENT_REPORT_COVERAGE_ACCEPTANCE.json`.

## Native local runtime

The pilot now runs under the foreground local launcher with native PostgreSQL queue `investment-local-0165c5819db1`, preserving the original portfolio URL, revision-7 workspace settings and accepted holdings/report hashes. A stopped-service backup was independently verified before handover, and an actual private BIT report preview completed through its linked native queue job without any financial save. See [runtime instructions](INVESTMENT_LOCAL_RUNTIME.md) and [cutover evidence](INVESTMENT_LOCAL_CUTOVER_ACCEPTANCE.json). No boot service, global scheduler, collector or external delivery worker was enabled.
