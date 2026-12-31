# Legacy fixture data and public BIT Capital funds

For the public snapshot, use the [quickstart](../README.md#quickstart) and `make demo`.
The commands below describe the older fictional fixture seed, not the packaged research dataset.
Do not run them against the restored demo database.


The single local database is `frontier` on Postgres port 5434. The current preview runs at
http://127.0.0.1:4173 with API port 8001 and the demo token `demo`.
Start it with `bash scripts/start-preview.sh`; see `docs/LOCAL_PREVIEW.md` for persistence and backups.

Run commands from `backend`, with `DATABASE_URL` pointing at the intended demo database:

```bash
python -m data.sample
python -m data.official.bit_capital
```

The first command refreshes fictional sample rows across intel, signals, and system. It adds 69 insights,
12 reports, 32 contract observations, 783 lab KPI points, 53 workflow run examples, 14 background tasks,
11 schedules, 10 evaluation run examples, and supporting evidence, prices, traces, candidates and alerts.
Failed, cancelled, paused and blocked records deliberately illustrate operational states. These are seeded
examples, not evidence of live execution or live investment research. No paid model or source calls are needed.

Each contract observation has a corresponding compute-deal insight, source item, evidence and story. Missing
contract insights cause seeding to fail instead of writing a broken link. Each area's clear and seed operations
commit together; a failure rolls back that area. Individual areas can be refreshed by passing `intel`, `signals`
or `system` (seed intel before signals on a fresh database).

The second command imports the pinned public catalogue in `data/bit-capital/catalogue.json`. It is independent
of the fictional seeder. The source is BIT Capital's official product catalogue, retrieved 15 November 2026.
Seven linked official factsheets disclose ten positions each as of 30 October 2026. Source URLs, PDF checksums,
retrieval dates, asset classes and portfolio weights are retained. The PDFs and extracted text are stored beside
the manifest. Weights retain their published percentages; partial holdings are never normalized to 100%.

All ten funds appear in the Portfolio selector. Seven display their published top ten; BIT Crypto Core, BIT Global
Technology Opportunities and BIT Crypto Opportunities display that holdings were not disclosed in the imported
public sources. Bond positions are separate instruments from shares in the same issuer. Securities without a
verified ticker keep a disclosure identity rather than an invented stock symbol.

Importing a public snapshot supersedes the earlier seed estimates for that fund, preserving graph history.
Reporting dates and retrieval dates are separate, so this import does not backdate when the app learned a holding.
Public weights coexist with fictional prices and insight examples; Portfolio labels this distinction. The import
does not fetch live prices or enable paid/live ingestion. Repeating it leaves 70 active holdings without duplicates.

Validation on 15 November 2026: 218 API responses passed, including every sample insight, report, run, task and
fund Portfolio endpoint; 23 browser routes rendered without request errors or JavaScript exceptions; all ten fund
selections displayed the expected holdings state, and the multi-asset bond detail preserved its selected fund
and 2.4% weight. TypeScript compilation passed. All 32 contract observations reference existing insights and
evidence. Machine-readable results are in `docs/sample-data-verification.json`.
