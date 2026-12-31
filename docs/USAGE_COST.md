# Admin → Usage & Cost

Workspace admins can open `/admin/usage`. Overview includes recorded token and call cost trends, previous-period comparisons, billing coverage, provider/model/family/agent/workflow/step/source/run/prompt/outcome breakdowns, an attributed call explorer, and CSV export. Settings manages workspace budgets and admin inbox alert thresholds. Read-only admins can inspect the page but cannot save settings.

## Accounting definitions

- Input includes provider-cached input tokens; output includes reasoning tokens. Total tokens = input + output. Application cache reuse adds a zero-cost call without rebilling the original tokens.
- Provider-reported amounts take precedence. Fallback amounts retain the rates and batch multiplier used when recorded. Existing historical costs are retained; old records have unknown collection provenance and activity mode.
- Demo, live, replay, and cache-only activity can be filtered independently for new call records. Batch mode is captured at dispatch, not when results arrive. Old unclassified activity stays under historical/unknown.
- Workspace totals use numeric-only aggregates across all owners. Breakdowns, insights, CSV, and call details show shared activity and the viewer's own private records. Other private prompts, identifiers, responses, errors, and receipts remain inaccessible.
- The ledger counts settled reservations once, plus legacy calls without reservations. Reserved and uncertain amounts remain separate commitments. Ledger amounts cover LLM and LLM batch categories, across all activity modes. Source charges are excluded from this LLM page; existing budget enforcement may also count source costs.
- Call charts use observation time. Ledger periods use reservation creation time and the current settlement status; they are a current reconciliation of the selected dispatch cohort, not a historical invoice snapshot. A late batch settlement can therefore differ from that period's call chart.
- Current budget remaining shows the tightest global limit across all activity, using current enforcement accounting (including non-LLM categories where applicable). It is independent of date and activity filters.
- Month-end forecast extrapolates recorded month-to-date ledger cost at a constant daily rate. It includes all modes, excludes pending and uncertain amounts, and starts after one elapsed day. It is an estimate, not a budget guarantee.
- Research unit cost includes all linked call attempts for visible successful workflow runs completed in the selected interval, including calls before the interval. Runs without linked calls are excluded. Successful-call unit cost instead divides selected-period call cost by successful calls, including cache hits.
- Savings from provider prompt caching are estimated only where recorded rate snapshots exist. Application cache reuse has no invented dollar savings. Cheaper-model and batch suggestions require checking quality and eligibility before changes.

## Budgets and alerts

Settings writes use existing budget enforcement and audit logging. Hard limits can only shrink; their enforcement action cannot be changed. The active workspace settings ceiling and deployment-wide ceilings still apply. Global hard-budget committed totals follow existing deployment-wide accounting. Alerts apply to global budgets only and include pending/uncertain liabilities. The existing five-minute watchdog delivers deduplicated admin inbox notifications at the configured threshold and at 100%, once per budget period. The worker must be running. Replay execution cannot send usage alerts.

## Installation and validation

Run the additive Alembic revision `0038_usage_cost` before restarting the backend/worker and serving the updated UI. Back up the application database through the normal deployment workflow. The initial feature build and preview used a separate local database. The requested local database upgrade was subsequently applied as recorded below; a matched backend and UI release has now been deployed as recorded in [Usage deployment](USAGE_DEPLOYMENT.md).

Validation covers reconciliation, privacy across owners/workspaces, admin authorization, hard-cap enforcement, filter boundaries, pagination, rate snapshots, unknown provider usage, application caching, research unit cost, notification deduplication, and the new migration. Browser checks use fictional records on desktop and a 390px mobile viewport.

Screenshots: [desktop](usage-cost-preview.jpg), [settings](usage-cost-settings-preview.jpg), [mobile](usage-cost-mobile-preview.jpg).

Validation results: 51 backend regression checks passed; the final provider/usage checks passed all 13 tests. The production UI build and 18 focused UI checks passed. The broader UI run reported two publication-dialog failures outside this feature.

## Applied local migration — 16 November 2026

The local `frontier` database was upgraded from `0035_watch_history` through `0036_port_execution_authority` and `0037_retained_scoring_history` to `0038_usage_cost`. A restored-copy rehearsal passed first. Original-column checksums matched for all 114 application tables both in rehearsal and on the frozen application database, including all 819 existing LLM call records. No seeding or test suite ran against the application database.

Final frozen backup: `data/backups/20261116T202315Z/frontier.dump`, with file assets, SHA-256 checksum, and `frontier-before.json` / `frontier-before.json.after.json` preservation checks. Rehearsal backup and checks: `data/backups/20261116T202148Z/`.

The local API and worker were paused for the final backup/upgrade/checks and then resumed. Health, workspace configuration, feed and run-list read probes returned HTTP 200. A matched Usage & Cost release was subsequently deployed and is included in the current Users & access release, with API, worker and pinned frontend on schema 0038. The page is available to workspace administrators; analyst access correctly returns 403. See [the authoritative deployment record](MAIN_PREVIEW_DEPLOYMENT.md) for current versions, validation, preservation checks and rollback.

## Deployment completed

The matched backend, worker and UI release is now active on the normal preview. See [Usage deployment](USAGE_DEPLOYMENT.md) for verification and backups. The earlier migration-only state described above is superseded by this release.
