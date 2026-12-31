# Local preview and persisted results

> **Current release — 16 November 2026:** the Users & access release is deployed with matched API, worker and pinned UI on schema `0038_usage_cost`. All 120 table and 51 file checksums were preserved; 32 backend and 150 UI tests passed on isolated/frozen sources. Only the main three-container app stack remains running. [Authoritative deployment, backup and rollback notes](MAIN_PREVIEW_DEPLOYMENT.md). Earlier dated deployment sections below are historical and superseded where they disagree. Newer concurrent navigation/layout work is not deployed.

The one local application database is **frontier**, on PostgreSQL port **5434**.
The database lives in Docker volume **frontier-intel_pgdata**, independently of API/UI containers.
The UI uses **http://localhost:4173**, with the API on **127.0.0.1:8001**.

Start or restart the same preview (this does not seed or clear the database):

```bash
bash scripts/start-preview.sh
```

The preview serves the selected release under `data/preview-ui/current`, rather than the changing `ui/dist` development output. Startup reuses those assets and validates their backend image marker. A fresh preview without release assets builds the UI once. A mismatched backend image or a different running UI is rejected before being treated as the selected release. The startup and backup scripts locate Postgres by its existing physical volume, so a Compose project rename does not start a competing database.
The backend configuration is `docker-compose.preview.yaml`. It explicitly targets `frontier`,
disables paid model calls, and mounts `data/` and `docs/` from this checkout.
A backend image rebuild alone does not publish a matched UI release. Validate the image, migrations and frontend together, then select their release assets before restarting. Ordinary `npm --prefix ui run build` writes development output and does not change the running preview.

## Recovered data and new executions

On 15 November 2026, the earlier records were found in `frontier_demo`, rather than lost.
That database was merged with 50 new public-source articles from `frontier_ui_preview`, then
renamed to `frontier`. Every legacy register entity was already present. The other 11 Frontier
working/test databases were archived and deleted. Databases belonging to other applications were untouched.

The recovered dataset includes explicitly fictional sample insights, traces, prices, forecasts,
and sample evaluation examples. Official BIT Capital holdings remain separately sourced. Newly
executed workflows and evaluation records are stored alongside the recovered records; this does
not turn the sample dataset into live investment research.

New cache-only runs completed for `frontier.events`, `frontier.morning_note`,
`frontier.weekly_digest_pm`, and `frontier.weekly_digest_ai`. The event analysis added no new
insights. A full evaluation measurement and a passing promotion-gate evaluation were stored.
A full measurement without a gate verdict is displayed as “measured”, not “failed”.
Some metrics may be unavailable when a cache response, gold label, or settled live outcome is absent.

## Backups

Create a database, file-asset, and evaluation backup:

```bash
bash scripts/backup-local.sh
```

Backups are under `data/backups/` and are excluded from Git. The consolidation archives in
`data/backups/consolidation-20261115/` include SHA-256 checksums and an inventory of every former
database. `frontier-combined-before-promotion-20261115.dump` also preserves the merged state.
The latest post-consolidation backup contains `frontier.dump`, `files.tar.gz`, and evaluation JSON.

To restore a backup after a database failure, first stop the API, create an empty `frontier`
database if needed, then restore into that empty database with `pg_restore --no-owner`.
Restore `files.tar.gz` into `data/`, then start the saved preview configuration.
Do not run `data.hydrate` or `data.sample` to restart the preview: those are explicit data-loading commands.
Do not remove the PostgreSQL volume when stopping containers.

## Configure optional service settings

Copy `.env.example` to `.env` and set only the services you intend to use. The demo needs no provider keys. Keep credentials local and exclude `.env` from version control. For email or Google sign-in in this preview, configure the provider to authorize `http://localhost:4173/api/auth/google/callback`.

## Requested background work

The preview now starts an API and worker. `INTERACTIVE_QUEUE=interactive` routes explicit background tasks and
manual Run now and UI Resume requests to the worker; workflow tasks also have the `pipelines` default. The worker consumes these two
queues. Periodic scheduling, ingestion, delivery and housekeeping queues remain separate in this local preview.
The regular production worker still consumes its configured full queue list.

Deep dives require approval, return a task link, and update the task detail until completion. A blocked memo is a
failed research task with its check failures, rather than a false success. Completion also creates a personal inbox
notification. In cache-only mode an uncached memo explicitly explains why research could not be produced; this does
not generate a fabricated successful memo. The worker and API share the same files mount and database.

Both processes initialize the LangGraph memory store before accepting work, so its initial concurrent-index setup
cannot wait on an active notification transaction. A worker startup failure now exits the process for its restart
policy to recover it.

## Current preview deployment

The normal API/worker are `fundthesia-ui-api` and `fundthesia-preview-worker`, using the complete
`fundthesia-backend:ui-preview` image and the checkout's current `data/` / `docs/` mounts. Postgres remains
`frontier-intel-postgres-1` on its original volume/network. Its schema is `0031_job_payload_privacy`.
The former `frontier-intel-ui-api` / `frontier-intel-preview-worker` containers are stopped; do not restart them
against the migrated database or patch modules into them.

The latest full upgrade was rehearsed on `frontier_privacy_rehearsal_20261116`, restored from the frozen normal backup.
Original-column checksums matched for 112 of 117 original tables; changes were migration metadata, connection/notification/
schedule ownership backfills and the recorded missing-source coverage gap. Saved research/chat/configuration counts
were preserved. Checks are in `data/backups/ui-workflow-20261116T1138/privacy-head-row-checks.json`; the final deployment
backup and prior UI are in `data/backups/20261116T115411Z/`. The previous backend image is retained as
`fundthesia-backend:before-privacy-20261116`; use it only with a matching restored database. The normal UI now uses
workspace-qualified addresses such as `http://localhost:4173/w/frontier/intel`.

Use **http://127.0.0.1:5174** for isolated browser tests (API 8002), keeping its session cookies separate from
normal localhost preview sign-ins. The isolated API/worker still have the legacy `frontier-intel-e2e-*` names.

### Workspace settings deployment — 16 November 2026

The normal preview now serves the verified workspace settings build and schema 0028. This migration adds a nullable
execution-configuration field to private agent thread ownership; it preserves existing research records.
Backup `data/backups/20261116T123303Z/` contains the frozen database and `ui-before-workspace.tar.gz`.
The previous schema-0027 backend is retained as `fundthesia-backend:before-workspace-20261116`; restore a matching
database before using that older image. The current source/image hashes for workspace API, agent runner, service
identity and migration 0028 matched after deployment. API and worker were recreated with the imported Ather
SMTP, Google and OpenRouter settings. Secrets remain in ignored `.env`; model execution stays cache-only.

### Watch automation deployment — 16 November 2026

Schema 0029 records the evidence boundary when a watch is reopened. Existing follow-up fields were checksum-
verified unchanged on the restored rehearsal database before deployment. The hourly watch maintenance task uses
`WATCH_MAINTENANCE_QUEUE=interactive` in this preview, so the running worker consumes it. Its trusted service
entrypoint evaluates each active member's personal rules in an independent owner scope and emits private inbox
notifications. Other periodic tasks still use their separate queues. Reopened watches wait for later evidence.

The current backup is `data/backups/20261116T125230Z/`, including frozen database and previous UI. The previous
backend image is `fundthesia-backend:before-watch-20261116` (schema 0028); use a matching restore for rollback.

### Replay and story ownership deployment — 16 November 2026

The current normal deployment is schema 0030, with replay write controls and consistent historical evidence
availability. Schema 0030 adds story workflow ownership; it was rehearsed on the restored clone and preserved
all original story/insight/watch/evidence/configuration fields in this dataset. The current backup is
`data/backups/20261116T130540Z/`, containing frozen database, prior UI and rehearsal/hash checks. Previous image
`fundthesia-backend:before-replay-20261116` is schema 0029; restore a matching database before rollback.

Normal browser acceptance verified replay-disabled actions, Back to live and preserved T1 scores. The running
worker still uses interactive,pipelines, including the opted-in hourly private-watch maintenance task.

### Inbox and queued-payload deployment — 16 November 2026

The current preview is schema 0031, with inbox pagination recovery, persistent filters, consistent workspace
broadcast visibility, atomic personal receipts and focused watch-alert links. The privacy migration preserves
original queued payloads/results while withholding unattributed legacy records pending ownership review. The
restored rehearsal retained all original fields in seven dead letters; no job-idempotency rows existed there.

Current backup: `data/backups/20261116T132541Z/`, including frozen database, previous UI and rehearsal/hash checks.
Previous backend: `fundthesia-backend:before-inbox-20261116` (schema 0030); use a matching restore for rollback.
Normal browser acceptance used read-only navigation; receipt mutations and synthetic notices stayed in frontier_e2e.

### Search UI deployment — 16 November 2026

The normal preview now serves the tested search UI with corrected focused-link keyboard activation, visible
loading/errors/retry, partial-service results and context refresh. This release replaced only ui/dist; API/worker
images were not restarted or promoted and schema stays 0031. UI rollback archive and verification manifest are in
`data/backups/ui-search-20261116T134441Z/`. The latest full DB backup remains `data/backups/20261116T132541Z/`.
The isolated API was stopped/restarted deliberately for search outage acceptance and is healthy again.

### Task/run history release — 16 November 2026

The current preview serves the tested task-detail recovery/cancel and paged workflow/task history release.
Schema remains 0031. The image and UI match the staged release; newer authority-hardening source edits are
not part of this deployed snapshot and still require validation. Current full backup and previous UI are in
`data/backups/20261116T141248Z/`; image rollback tag is `fundthesia-backend:before-history-20261116` (also schema
0031). Restore the matching frontend/backend pair together. Normal browser verified older persisted run detail
and return to page two; synthetic history and cancellation/outage checks stayed in frontier_e2e.


## Latest authority/recovery release — 16 November

Normal preview is now on schema **0033_delivery_bindings** with the immutable
`fundthesia-backend:ui-authority-audit-20261116` image (also tagged `ui-preview`). API and worker match that tested
snapshot. The UI uses the tested staged build from `/tmp/fundthesia-authority-release-20261116/ui/dist`.
Validation: 86 backend checks, 113 UI tests across 24 files, production build, migration rehearsal and normal
browser/read probes pass. Saved research counts are unchanged. Authority propagation, delivery clearing and
PostgreSQL checkpoint recovery are verified in UI_WORKFLOW_AUDIT.md.

Backup: `data/backups/20261116T143621Z`, including frozen `frontier-final.dump`, matching old UI, old-image tag
`fundthesia-backend:before-authority-20261116`, checksums and deployment manifests. The old pair uses schema 0031;
restore into a separate database for a matched rollback rather than forcing ownership-protected downgrades.
Newer concurrent source changes remain excluded from this release; the deployment manifest names them.
The isolated browser API/worker on 8002 now also use the immutable candidate image rather than a source mount.
Temporary preflight 8003/5175 was removed. Ather credentials remain configured; provider calls remain cache-only.


## Isolated watch-history acceptance — 16 November

The normal backend remains schema 0033. Watch-history candidate acceptance is separately available at
http://watch.localhost:5176 with API 8004, image `fundthesia-backend:ui-watch-history-20261116` and copied database
`frontier_watch_history_e2e_20261116` on schema 0035. Its hostname isolates session cookies from other previews.
No worker runs against this copied database. The test API/UI remain up for the next acceptance pass.
The normal ui/dist was rebuilt by concurrent work and no longer matches the tested authority UI; do not infer
normal release parity from the isolated candidate. Validate newer source/migrations and stable release assets
before a coherent promotion. Full details and exact backup/report paths are in UI_WORKFLOW_AUDIT.md.


## Current release — watch history and stable assets

Normal and original isolated APIs/workers now run `fundthesia-backend:ui-watch-history-20261116` at schema 0035.
Normal frontend 4173 serves `data/preview-ui/current`, selecting `watch-history-20261116`, via PREVIEW_DIST.
Its backend-image marker is verified by startup; source builds in ui/dist do not change this selection.
`bash scripts/start-preview.sh` reuses the matched running preview and rejects mismatched image/UI selections.
The copied history preview on watch.localhost:5176 / 8004 remains available for historical fixtures.
Validation: 81 backend integration checks, 23 publication/port checks, 25 final overlapping focused checks,
116 UI tests, final build, migration rehearsal and deployed browser/read checks pass. Saved research counts
and T1 scores are preserved. Backup and rollout details are in UI_WORKFLOW_AUDIT.md and
`data/backups/20261116T152045Z/deployed-watch-history-checks.json`. Previous image/UI belong to schema 0033;
restore a separate backup database for a matched rollback. Newer source work remains outside this release.


## Current UI selection — evidence choices

Normal 4173 now selects `data/preview-ui/evidence-choice-20261116` through current. Backend image/schema remain
the tested watch-history release / 0035. This UI-only update shows source URLs/references on evidence choices
and review, and fixes first-key readiness. Final UI suite: 120 tests across 26 files; production build passes.
The typed-badge pipeline fixture now passes all 17 pipeline checks without changing production numeric code.
Backup: `data/backups/evidence-choice-20261116`; rollback can reselect the previous watch-history UI on the same
backend/schema. Source builds remain separate from served assets. Normal frontend process handle is 39323; the
copied evidence preview on 5176 uses handle 21472. Mobile emulation was declined by browser approval review and
is unverified; no emulation change remains. See UI_WORKFLOW_AUDIT.md for exact evidence and remaining acceptance.

## Current release — generic workspaces, 16 November 2026

The main preview now serves the full workspace implementation from source commit `e38b7f9`, using matched API,
worker and UI builds. The original Frontier workspace and database remain in place on schema 0035. Saved data
and all 50 files are checksum-preserved; only worker registration changed. No unit tests or sample seeding ran.
See [MAIN_PREVIEW_DEPLOYMENT.md](MAIN_PREVIEW_DEPLOYMENT.md) for the authoritative release, backup and verification
record. The new selected UI directory is `data/preview-ui/workspace-20261116t161812z`.


## Usage database migration — 16 November 2026

The local `frontier` database is now **0038_usage_cost**, including required revisions 0036 and 0037. The requested migration was rehearsed on a restored copy and checksum-verified across all 114 original application tables before services resumed. Frozen backup: `data/backups/20261116T202315Z/`. API health/configuration/feed/run read probes pass.

The running API/worker image and selected UI assets have **not** been redeployed. That existing image predates the new migration files; deploy an updated matched backend/worker/UI release before restarting those containers. The new Usage & Cost page requires that release. Details: [Usage & Cost](USAGE_COST.md#applied-local-migration--16-november-2026).


## Current release — Usage & Cost, 16 November 2026

The normal API and worker now run the matched Usage & Cost image on schema **0038_usage_cost**. Normal UI port 4173 selects the tested release at the current project location. Startup image-marker validation is restored. The existing five-minute watchdog uses the consumed interactive queue for budget alerts; model calls remain cache-only. All 115 application tables and 50 saved files passed preservation checks. See [Usage deployment](USAGE_DEPLOYMENT.md) for the authoritative image, source snapshot, backups, validation and rollback notes. Workspace admin sign-in is required for `/w/frontier/admin/usage`; the current demo analyst does not have that access.
