# Historical public-source collection

A dataset has one immutable UTC interval, `[start, end)`, and a resumable manifest. The default window is the last 90 completed UTC days. Publication dates select items; actual capture time remains separate. This produces retrospective research, not evidence that the service detected a development when it happened.

## Collect

Run from `backend` with the intended `DATABASE_URL` and connector credentials set. `--service` selects the local maintenance identity; it does not bypass source billing caps.

```sh
python -m services.cli --workspace frontier --service historical-collect \
  --dataset research90 --start 2026-08-30 --end 2026-11-28

python -m services.cli --workspace frontier --service historical-collect \
  --dataset research90 --start 2026-08-30 --end 2026-11-28 \
  --sources rss crawl arxiv github huggingface x youtube job_board edgar \
  --execute --concurrency 2 --max-records 3000 --connection-timeout 480
```

The first command inventories configured enabled connections without network requests. The second fetches them. Repeat the same dataset/window to resume partial source cursors. Completed accessible queries with unchanged configuration are skipped unless `--retry-complete` is set. Sources without configured enabled connections are not implicitly created.

Live cursors and snapshot diffs have separate stream keys from historical collection. A database advisory lock prevents simultaneous live/historical sync of one connection. A manifest file lock prevents simultaneous collectors or processors from overwriting dataset state. Raw capture and cursor advancement commit together. Timeouts preserve already committed pages; the current uncommitted page may be fetched again. Monthly X usage is shared across the live and historical streams of the connection.

Review `data/historical/<workspace>-<dataset>.json`. `complete_accessible_query` describes the selected provider query, not universal coverage of the source or entity. Empty successful queries, incomplete pagination, inaccessible endpoints, budget stops, and missing dates remain distinct outcomes. Source counts can include records captured earlier; the manifest includes per-run fetched/new/updated counts and publication-window totals.

## Source limitations

| Source | Historical behavior | Limitation |
| --- | --- | --- |
| X | Fixed-date account timelines; explicit `history_mode: archive` uses full-archive search for configured accounts; durable page tokens | Access entitlement, deletion, timeline retention and budgets apply. No automatic paid archive fallback. Configured broad recent-search queries are not reconstructed by the account-history collector. |
| GitHub | Paginated public repository creation and releases | Release discovery is limited to configured repositories or the configured per-owner repository limit. Current profiles, contributors and statistics are not historical events. |
| Hugging Face | Paginated repository creation; configured daily-paper dates | Model cards and metrics are captured now, not reconstructed historical versions. Card retrieval has a separate bound. |
| arXiv | Date-constrained author query with durable offsets | Current revision metadata can differ from the original publication. |
| RSS, crawl, sitemap, YouTube | Existing public feed/index/archive surface | Feed depth and reachable pages limit coverage; old publication dates do not prove historical observation. |
| Job boards | Currently open roles with explicit publication dates | Removed roles and historical headcount cannot be reconstructed. Update-only dates are excluded. |
| SEC EDGAR | Recent filing index, selected documents and configured full-text queries | Older submission archive files are not automatically traversed; full-text query result cap is explicit. |

Other configured adapters use the same fixed-window admission and isolated cursors. Missing native coverage receipts remain partial/unverified rather than being promoted to success.

## X cost bounds

Paid requests require an operator-verified `CONNECTOR_MAX_REQUEST_USD_X` envelope and `USD_TO_EUR`. Optional `CONNECTOR_UNIT_USD_X_POST` and `CONNECTOR_UNIT_USD_X_USER` calculate smaller conservative endpoint bounds. Verify those rates against the actual account plan before setting them. Unknown endpoints or expansions retain the full envelope; a calculated maximum larger than the envelope stops the request. Reservations remain uncertain until an actual billing receipt is reconciled. The collector does not raise global or workspace spend limits.

## Process chronologically

After collection completes, run:

```sh
python -m services.cli --workspace frontier --service historical-process \
  --manifest ../data/historical/frontier-research90.json \
  --period-days 7 --max-periods 1 --max-items 150 --reports
```

Processing freezes a capture cutoff and uses immutable snapshots, publication-time weekly windows, and a stable dataset research namespace. Subsequent collection into that dataset is rejected; use a new dataset ID for new capture. Existing in-flight workflow runs are inspected rather than blindly restarted. `--retry-failed` explicitly retries terminal failures. `--max-items` bounds one source batch. A period with remaining sources is recorded as `partial_capacity`; rerunning continues that same period before advancing. Pending model stages or abstentions are recorded as incomplete and require inspection plus `--retry-failed`. A workflow returning success is not sufficient to mark an incomplete period complete. Increase `--max-periods` or rerun to continue subsequent chronological periods. Configured audience digest workflows run only after the whole period completes, including a shortened final period. Live sync and live alert delivery remain disabled in this mode.

LLM costs are still subject to normal budgets. A budget stop is an incomplete processing run, not an accepted empty report. Existing legacy findings must not be mixed into model-owned retrospective reports.

For a bounded retry, add `--retry-failed --max-items 20 --max-periods 1 --budget-usd 0.05` and omit `--reports`. This lowers the copied workflow cap and creates a matching run-scoped spending ceiling checked by the gateway, including concurrent reservations. Existing global limits remain unchanged. The explicit spending bound supports one batch only; it rejects multi-period or report-generating invocations so the requested amount cannot accidentally multiply across runs. A budget refusal leaves the batch incomplete and preserves its checkpoint.

For an explicitly sampled test across dates, `--period-index 0` selects the first frozen interval, `1` the second, and so on. Combine it with `--max-items 3 --max-periods 1 --budget-usd 0.08`; omit `--reports`. It takes the earliest remaining eligible items in that interval, not a representative random sample. The journal and run parameters label the sampling policy and count unfinished preceding periods. Period synthesis and report generation are disabled. Unselected items and unresolved stages remain incomplete; sampling never claims full 90-day processing. Existing journal boundaries cannot be changed by changing `--period-days`.

## Safe demo restore

`make demo` uses a separate Compose project, explicit project-specific database volume/network names, and default ports Postgres 5435, API 8002, UI 5174. This overrides the base Compose file's fixed legacy physical resource names; a project flag alone would not isolate those resources. API and worker are stopped before hydration; the worker remains stopped after startup. Hydration refuses a nonempty database before migration or restore. The explicit `python -m data.hydrate --reset` option authorizes destructive replacement and should only target a designated disposable demo database. Demo LLM mode is cache-only; uncached research is unavailable rather than silently spending money.

## Sanitize and package a public research demo

`python -m data.export_demo` first takes a consistent dump into a temporary directory, restores it into a newly named disposable export database, and audits that clone. It never truncates, sanitizes, or disconnects the runtime database. The default is audit-only; add `--export` to replace distributable artifacts only after the audit passes.

The export policy retains the selected public research workspace, public connector items and immutable evidence, public workflow receipts, the cache entries tied to those workflows, and accepted portfolio snapshots with public-URL provenance. Unknown tables, chats, goals, agent checkpoints, notifications, delivery queues, tokens, sessions, uploaded knowledge documents, and private traces are emptied. Connector credentials and configuration are removed and connectors are disabled. The named demo users have generic addresses; authentication tokens are not exported. Portfolio ownership is retained, so shared public snapshots and workspace-visible implications remain readable by demo/reviewer members.

Export refuses unknown connector types, nonpublic source URLs, private provider records, unreviewed users, private portfolio research, credential fields in configuration, or detected credential values in retained rows and blobs. Append-only database triggers are bypassed only inside the named disposable clone and restored before creating distributable dumps. The clone is dropped on success or failure.

Use PostgreSQL clients matching the server. `PG_DUMP_BIN` and `PG_RESTORE_BIN` can select local client binaries. For an existing local Postgres container, `PG_CLIENT_CONTAINER=<container-name>` uses that container's matching clients. The database credentials remain in subprocess environment variables, not printed command arguments.

Successful export produces:

- `data/demo.dump`: sanitized research database with empty LLM cache data.
- `data/llm_cache.dump`: response cache referenced by approved public workflows and explicit public decision receipts.
- `data/demo-blobs.tar.gz`: only referenced content-addressed raw sources, public portfolio files, and original public disclosure PDFs, including reviewed inputs that were not accepted as holdings.
- `data/demo-manifest.json`: policy/version, retained counts, omitted tables, blob hashes, and artifact hashes.

Hydration verifies all artifact hashes and the exact blob inventory before restoring SQL. This prevents a database-only demo from silently losing raw citation material. It seeds explicit `demo` and `reviewer` login tokens through normal bootstrap; `make demo` enables demo login, clears an inherited admin token, uses cache-only LLM mode, and leaves collection workers stopped. Demo ports bind only to `127.0.0.1`. The demo uses normal Docker networking so published localhost ports work. Cache-only LLM mode, disabled source connections, and a stopped worker prevent automated fetching and model spending; this is not a network air gap. Uncached interactions remain unavailable. Keep the runtime demonstration's incomplete coverage labels and retrospective dates in the exported data.

The bundle targets committed schema `0060_comparison_fx`. If the local source has the unrelated working-tree `0061_agent_goals` migration, the exporter runs its actual Alembic downgrade inside the sanitized clone, verifies that `agent_goals` was removed, and records source/target revisions in the manifest. It never stamps around unapplied schema or downgrades the runtime database. Hydration subsequently upgrades to the checkout's own migration head.

Workflow privacy follows the application's execution rules as well as namespaces: agent-triggered runs, background-task-linked runs, private evidence, and their dependent findings/products are excluded before task-owner tables are discarded. Cache entries survive only when referenced by the remaining approved public workflows or validated public decision receipts. The audit records those exclusions separately from public-data preservation checks.

Standalone model-call provenance is retained only when explicitly referenced by a retained public fund assessment, identity decision, LLM-authored Directory decision, or public disclosure review with validated PDF provenance. Its call metadata and associated response cache stay together. Legacy decisions without a call ID are counted as metadata-only lineage; the exporter does not guess a matching call. A pending public portfolio import can be exported only with a public source URL and retained, hash-matched original PDF in the approved public-disclosure blob namespace. Its status remains staged; export never accepts it or changes the active portfolio snapshot.
