# Ather port implementation

Implemented in the local `frontier-intel` checkout on 15 November 2026. The style direction was updated by the owner: merge Ather's interactions
and layouts with the new Codex visual system.

## Delivered

- React 19, Router 8, Tailwind 4, Vite 8, TypeScript 7, Motion 14, current Radix controls and locked npm versions.
- Ather's shared button, card, badge, input, textarea, select, checkbox, label, progress and radio controls, plus
  pagination. Their tokens resolve to the existing Codex light/dark palette. Semantic colours for evidence, tiers,
  bull/bear and replay retain their meanings. Dark, light and OS-following themes share one preference.
- One collapsible app sidebar with navigation, new chat, recents, combined conversation/entity/insight search,
  footer account controls and mobile drawer. A separate admin shell uses the same tokens. The main pane scrolls;
  the chat message list scrolls separately from its composer.
- Persistent, owned conversations and messages. Unique request IDs deduplicate sends; a locked conversation row
  prevents simultaneous turns. Search includes message text. Renaming and soft archiving are exposed by the API.
- Frontier's existing agent runtime, with live tool START/PROGRESS/END events. Events are stored before delivery
  and replayed using Last-Event-ID. Disconnects do not resubmit agent work. Cancel explicitly records the stopped
  turn; server restarts record an interruption instead of silently replaying a potentially paid operation.
- Chat citations, run links, feedback, approval/clarification blocks, watch offers, quick prompts, copy response,
  IME-safe input and read-only enforcement. Conversations pin audience and replay date when created.
- Token-to-session login, email OTP, Google OAuth code flow, logout, HttpOnly session cookies, CSRF protection,
  expiring hashed tokens and codes, OTP attempt limits, workspace permission grants and existing bearer support.
- Admin Requests, feedback Inbox, Agents, model settings, Schedules, Connectors, Experiments, Evals/Quality,
  Tools/MCP catalog, Users, Prompt templates, Skills, Memory, Documents, Wiki and File store. Pipeline Runs,
  Register, Filtered, Ops and Tasks retain their behavior under `/admin`. `/system/*` redirects retain queries
  and fragments; old API routes remain compatible.
- Config editors save validated drafts through Frontier's versioned store. Existing evaluation, approval and
  publication policy still controls activation. Operators can enable/disable connections; admins can provision
  users and change another user's role/read-only status. User creation never sends invitations automatically.
- Text/PDF document ingestion, chunk indexing and pgvector retrieval; wiki compilation mirrors selected source
  documents with source IDs. File bytes use the existing content-addressed local/S3/MinIO blob abstraction.
- One personal notification inbox for scheduler notifications, resolved watches and chat completions. Admin
  Inbox remains feedback triage. App-level completion toasts link to responses completed on another page.

## Integration choices

This is an adaptation to Frontier's working services, rather than a copy of Ather's old supervisor and persistence
stack. Existing Frontier roles remain authoritative; session permissions map them to console capabilities. The
single existing workspace is `frontier`. No iframe/embed or Ather-only RFQ, image-edit, 3D or spreadsheet services
were introduced.

The Codex theme remains the colour source. Existing intel widgets retain their semantic CSS in the Tailwind
components layer (`ui/src/frontier.css`), allowing utilities and Ather controls to override styling without changing
citation, evidence or rule-table behavior. The old Ask page, Nav and stylesheet entry point were removed.

Experiments uses the durable Frontier trial ledger. Wiki compilation is a deterministic source mirror; it does not
invent an LLM summary. The existing `EMBED_BACKEND=hash` preview explicitly labels retrieval as keyword based;
configured fastembed uses semantic retrieval. External MCP catalogs are fetched only when the user requests them.

## Authentication configuration

API-token login works without an external identity provider. Email and Google options are shown only when their
provider settings exist; accounts must be provisioned first. See `.env.example` for `AUTH_SMTP_*`, `GOOGLE_CLIENT_*`
and `GOOGLE_REDIRECT_URI`. Google redirects through `/api/auth/google/callback`, then the bare `/auth/callback` page.

The backend defaults to secure cookies. Local HTTP compose sets `AUTH_COOKIE_SECURE=0`; use `1` behind HTTPS.
Session-authenticated writes require `X-CSRF-Token`, sourced by the UI from the non-HttpOnly CSRF cookie. Existing
bearer tokens retain their existing authorization rules. No provider credentials were created or copied.

Chat execution currently uses the existing single API process. Run one API worker, as both compose files do.
Horizontal API replication requires moving turn execution and cancellation into the durable worker queue before
using multiple workers; startup interruption recovery must then use worker leases instead of process startup.

## Migration and recovery

Additive migrations: `0010_ather_chat`, `0011_ather_knowledge`, `0012_ather_sessions`.
The existing local database and blobs were backed up to `data/backups/20261115T201631Z` before migration. Existing
insights, reports, scorecards and evaluations are not reseeded. Preview startup applies migrations before serving.

To rebuild the preview backend after source changes:

```sh
docker build -t fundthesia-backend:ui-preview backend
docker compose -f docker-compose.preview.yaml up -d --no-build
npm --prefix ui run build
```

The frontend needs Node 22.22.2+, supported Node 24.15+, or Node 26+. The host's Node 25 runs the checks but is
outside Vitest/jsdom's declared support range. Production UI images use Node 22.

## Validation

- UI production build and 24 UI tests passed. Browser checks covered light/dark themes, the mobile drawer,
  mobile chat, persistent conversation reload and all 19 analyst-accessible admin pages.
- Ten final port acceptance tests passed, including a scripted real agent and mocked Google code flow.
  The earlier combined port/API/auth/data-plane regression run passed all 35 checks.
- Full offline backend run: 489 passed, 17 failed (506 collected before the final lens test was added).
  Full output is in `ATHER_PORT_FULL_TESTS.txt`. All 17 failures reproduced with this port reverted;
  `ATHER_PORT_BASELINE_TESTS.txt` records that comparison. The final ten port acceptance tests separately passed.
- Expanded agent run: 44 passed, 3 failed. The new end-to-end scripted agent test passed, verifying tool events and
  the persisted answer without a live provider.
- All three expanded failures also reproduced in a temporary copy with this port's changes reverted:
  `test_one_operation_three_surfaces_one_audit_row_each` expects a different denied exception type;
  `test_data_mount_extracted_is_clock_filtered` and `test_data_files_hide_future_outputs_and_symlinks` expect files
  without the newer snapshot eligibility metadata. They are not suppressed or counted as passing.
- Fresh-database migration, downgrade to `0009_review`, and re-upgrade to head passed.
- Live email delivery and Google account login are not exercised without provider configuration. The OTP flow,
  replay protection, session/CSRF behavior, owner isolation, SSE cursor replay, readonly permissions, blob downloads,
  wiki compilation and document retrieval are covered by offline integration tests.

The local preview API was rebuilt and recreated with the final source. The saved chat, 28 scorecards and
13 evaluations persisted. Temporary port-test databases were removed after validation.

## 16 November — Ather environment integration

Imported applicable service settings from the owner's Ather `.env` into Frontier's ignored, mode-0600 `.env`.
`scripts/import-ather-env.py` performs the repeatable import and prints names only. It copies supported variables,
maps `SMTP_*` / `EMAIL_FROM` to `AUTH_SMTP_*`, and preserves Frontier's database, service addresses and encryption
key. Ather's configured administrator email is provisioned locally; no invitation or test email was sent.
SMTP connection, STARTTLS and authentication passed. Email and Google sign-in appear before the collapsed API-token
fallback. The SMTP TLS preference is respected. OpenRouter credentials are available to the existing gateway;
the local preview retains `LLM_MODE=cache_only`.

Google needs `http://localhost:4173/api/auth/google/callback` added to the existing OAuth client's authorized redirect
URIs. Ather's port-9095 callback cannot be reused because it returns the browser to Ather. A real Google login has
not been exercised. Providers and integrations absent from Frontier are not enabled by copying unrelated settings.
Ather's database and project-specific paths are not imported. The local API was rebuilt and recreated with these
settings. The browser verified the new sign-in options; see `ather-signin-preview.jpg`.

Rechecked the source and running configuration on 16 November: every populated Ather setting read by the
current backend matches the imported value, and all configured SMTP aliases match. Both the running API and
worker match the ten configured Google, OpenRouter, SMTP and administrator settings checked. Values were not
printed; `.env` remains ignored with mode 0600. The normal browser shows email and Google sign-in with the API
token fallback collapsed; current evidence is `ather-env-signin-verified.jpg`. Preview model calls remain
cache-only. Source-only browser/proxy, telemetry and Ather infrastructure settings have no corresponding
Frontier service and are not treated as functioning integrations merely by copying them.

## Browser workflow hardening — 16 November

See [UI_WORKFLOW_AUDIT.md](UI_WORKFLOW_AUDIT.md) for exercised interactions and remaining coverage. The preview now
runs a worker for explicitly requested jobs and workflow runs. Deep-dive approvals, task polling and notifications,
manual schedule status/trace, truthful blocked-memo outcomes, report lint/role visibility and memory initialization
were fixed and verified. Latest focused validation: 29 UI tests, 28 backend checks, production build and Ruff pass.
The broad UI audit is still active; these checks are not a claim that every UI path has been verified.

## Research browsing — 16 November

URL-backed feed/report/book controls now retain browsing context across detail navigation. Keyboard Enter respects
native actions, and j/o selection survives Back. Fixed omitted thesis detail scorecards, native date-input handling
and ambiguous cross-year KPI axes. Verified the changes in the browser and the deployed preview, including actual
stale-build reload recovery. Validation: 35 UI tests, production build and 14 focused backend checks. The broader
workflow audit remains active in `UI_WORKFLOW_AUDIT.md`.

## Admin workflow verification — 16 November

The checkout now lives under `fundthesia` as the concurrent rename proceeds. Fixed browser-suppressed native
register prompts, promotions that did not create tracked records, undo eligibility and managed-connector pauses
being lost during reconciliation (including stale imported channel links). Browser exercised register
cancel/Escape/promote/reject/revert, memory persistence, quick-prompt execution, draft validation and connector
pause/restore. Validation: 37 UI tests, production build, 27 focused backend checks and Ruff pass. See
`UI_WORKFLOW_AUDIT.md` for precise evidence, pending cases and the targeted runtime deployment during the rename.
