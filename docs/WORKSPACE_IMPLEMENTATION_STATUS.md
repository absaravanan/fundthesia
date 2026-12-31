# Fundthesia workspace implementation

Updated: 16 November 2026. Local repository: `fundthesia`, branch `main`. Implementation complete locally; no hosted remote is configured.

The application now uses a workspace as its shared ownership and configuration boundary. A project or template is not required. All members use one active settings revision and shared catalog; joining does not create a personal copy. Published insights and reports are shared workspace records. Chats, attachments, drafts, working memory and their derived execution details remain private to their owner, including against workspace administrators. Explicit publication shares only a selected verified artifact and consented evidence.

## Implemented

- Workspace creation, switching, membership roles, audience grants, read-only restrictions, archive/restore and last-administrator protection. Workspace-qualified URLs and membership checks apply to APIs, agent tools, MCP, CLI and workers. Request and job authority cannot expand after a promotion.
- Workspace-owned domain storage, natural keys, joins, identity-map access, exports, files, vector retrieval, graph memory, cache entries, background tasks, notifications and audit chains. Raw owned-table operations require explicit guarded paths. Detailed billing remains private; numeric accounting includes every member's spend and pending reservations.
- Versioned settings and catalog lifecycle with schema/reference validation, exact-hash checks, atomic publication, concurrent-edit protection, historical versions and restoration as a new revision. Configuration invalidation preserves unsaved edits while blocking stale writes. Credentials use encrypted connections and write-only destinations, with historical-body and diff redaction.
- Configurable audiences, presentation, insight filters/lanes, entity types and typed fields, navigation, optional capabilities, default agent/pack/fund, source filters, rules, workflows, outputs, budgets, retention and automatic publication policy. Referenced definitions cannot silently disappear. Frontier compatibility is resolved from its migration provenance; new workspaces start with generic research defaults and no inherited sources or credentials.
- Shared typed entity list/detail/create/edit, stable IDs, legacy catalog type compatibility, optimistic concurrency and immutable field/name snapshots for replay. Generic search and feed entity filters support custom types.
- Private chat/checkpoint/retrieval/stream ownership, private derived stories and measurements, owner-bound held-call and batch recovery, and revalidation of revoked memberships before delayed execution. Unknown historical private ownership is quarantined without deleting bytes.
- Selected insight publication with preview, evidence consent, verification, optional independent review, idempotency, duplicate linking, canonical attribution, revisions, corrections, retractions and history. A source chat's deletion does not delete the shared artifact.
- Real connector → generic monitor → verified candidates → private/review/shared publication → report. Fresh live collection precedes the frozen analysis cutoff; replay retains its explicit cutoff. External delivery renders canonical shared content and rechecks the actor, policy and published revision before sending. Destination tests use intercepted transports.
- Fundthesia repository/package/branding/CI/Compose image names. Legacy database, durable volume/network identities, encryption defaults, historical hashes and pack IDs are deliberately preserved.

## Migration and acceptance evidence

The migration chain is linear through **0035_watch_history**. A fresh isolated installation reaches this head. A representative saved backup upgraded to the same head; [WORKSPACE_RESTORE_VERIFICATION.json](WORKSPACE_RESTORE_VERIFICATION.json) compares original columns across **114 tables** with **zero unexpected changes**. Legacy evidence with unavailable source rows is explicitly recorded as a coverage gap; it is not fabricated or silently discarded.

[WORKSPACE_OWNERSHIP.md](WORKSPACE_OWNERSHIP.md) inventories ORM and non-ORM ownership. [UI_WORKFLOW_AUDIT.md](UI_WORKFLOW_AUDIT.md) and [LOCAL_PREVIEW.md](LOCAL_PREVIEW.md) record separate staged-browser and deployment snapshots; their historical entries are not claims that the latest source is deployed.

Current release checks:

| Check | Evidence |
|---|---|
| Full backend regression | **652 passed**; WORKSPACE_FULL_TESTS.txt |
| UI suites | Earlier complete run: **124 passed**. Last run: **124 passed, 1 failed** during a concurrent source-reference change; the corresponding type/render fix is present and the final build passes. No further unit rerun, as requested. WORKSPACE_UI_TESTS.txt retains the actual result. |
| UI production build | Passed after final changes; WORKSPACE_UI_BUILD.txt |
| Container and Compose | Backend image `fundthesia-backend:workspace-complete` built; core/preview Compose configuration valid |
| Model/migration parity | No new upgrade operations detected; WORKSPACE_SCHEMA_CHECK.txt |
| Final setup/module/privacy/API acceptance | **49 passed**; WORKSPACE_RELEASE_TESTS.txt, after the full backend run |
| Generic audience/catalog/entity/delivery acceptance | **29 passed**; WORKSPACE_GENERIC_METADATA_TESTS.txt |
| Saved backup parity | Head 0035, 114 tables, zero unexpected changes |
| Fresh database installation | Head 0035; WORKSPACE_FRESH_INSTALL.txt |

## Setup, delivery and verification limits

All implementation gates are addressed. New workspaces still begin with `runtime_ready=false` as an explicit setup state. After configuration review, a writable administrator can select **Start workspace research**. The API validates the expected settings revision, content hash and runtime references, records activation and opens research routes. Activation is idempotent and does not start ingestion, schedules, publication or external delivery. Unauthorized, read-only, stale and archived access remain blocked.

[WORKSPACE_GENERIC_ACCEPTANCE.md](WORKSPACE_GENERIC_ACCEPTANCE.md) records the isolated credit-research browser proof: custom labels/entity fields, one canonical shared insight/report, and a second member denied the first member's private chat. The main Frontier sample preview was separately opened and verified at `http://localhost:4173/w/frontier/intel`, including its existing insights and optional modules. Its saved data is preserved.

The full backend suite and final 49-check release group pass. The final frontend and backend container builds pass. The final UI unit run includes one source-reference failure observed while that component was being changed concurrently; the required type and source-reference rendering are now present. That single case was reviewed against its assertion and compiled, but was not rerun after the user asked to stop repeated unit tests for small changes. The report is retained rather than relabeled as a pass. Earlier complete UI validation passed 124 cases.

Historical replay fixtures now specify a shared replay namespace when testing idempotency or updates. Signal fixtures persist real evidence and successful source coverage; comparison fixtures supply compatible protocol/licence metadata. Quote-failure classification retains its original reason, and stack projection retains configured licence metadata. Verification and privacy checks were not weakened.

The latest implementation is committed locally and built as `fundthesia-backend:workspace-complete`. The full implementation is now deployed to the main preview with the original Frontier sample workspace and data preserved. See [MAIN_PREVIEW_DEPLOYMENT.md](MAIN_PREVIEW_DEPLOYMENT.md) for matched image/UI IDs, backup and checksum evidence. No unit tests were rerun during deployment. Remote setup remains separate. No live provider spending or external notification was part of acceptance. Historical API aliases are scheduled for removal in the next breaking release (v0.3).
