# Run the local investment pilot

`scripts/investment-local.py` runs the API, UI and a dedicated native PostgreSQL background worker as one foreground process. It uses the existing application and checked-in migrations. It performs no database creation, migration, bootstrap, import acceptance or financial saving.

The shared BIT Capital preview now runs through this launcher at [Portfolio](http://127.0.0.1:5186/w/frontier/intel/book?fund=fund%3Abit_global_technology_leaders_r_i), using the durable PostgreSQL queue `investment-local-0165c5819db1`. The handover followed an idle-work check and an independently verified backup with the old services stopped. See [cutover evidence](INVESTMENT_LOCAL_CUTOVER_ACCEPTANCE.json).

Before starting another instance on these ports, stop the current launcher through its owning terminal/session. Occupied ports are rejected; existing processes are never replaced automatically. The foreground launcher is running in the development session; it is not installed as a machine boot service.

## Configuration and startup

Use the backend Python environment with the repository's dependencies and the existing installed UI dependencies. Set these environment variables explicitly through the environment's normal secret configuration:

- `DATABASE_URL`: the selected local PostgreSQL pilot database, distinct from the application's default `frontier` database.
- `BLOB_DIR` and `DATA_ROOT`: separate, existing absolute directories containing the selected pilot's original blobs and files. Use the same stores again on restart. The development preview currently uses `/private/tmp/fundthesia-investment-blobs` and `/private/tmp/fundthesia-investment-files`; temporary development paths are not a long-term storage policy.
- Existing authentication configuration, including `ADMIN_TOKEN` where used. `DEMO_USERS_ENABLED=1` enables the existing local demonstration identities; the launcher does not enable them itself or create accounts.

The launcher sets cache-only models, local blob storage, native PostgreSQL jobs, no startup bootstrap and no automatic worker migration. A separate job database and S3 stores are unsupported by this local launcher.

From the checkout root:

```sh
/path/to/backend/python scripts/investment-local.py \
  --expected-database fundthesia_investments_dev_20261116 check

/path/to/backend/python scripts/investment-local.py \
  --expected-database fundthesia_investments_dev_20261116 \
  --api-port 8010 --ui-port 5186 start
```

`check` verifies the connected database name, exact checkout migration head, queue schema, local stores and UI dependency presence without starting services. A mismatched migration head requires a separate backup/migration procedure. The launcher never silently upgrades an existing database.

`start` binds only to `127.0.0.1`, starts API/UI/worker child process groups and waits for API/UI health checks. The API has no source reloader. The UI uses the existing development server. A child exit makes the launcher stop its remaining children and return failure. Ctrl-C or SIGTERM requests shutdown; the launcher waits for its children and stops only the process groups it created. It does not install a boot service or automatically restart failed processes.

## Durable queue and recovery

The queue defaults to `investment-local-` plus a stable hash of the selected database name. `INVESTMENT_LOCAL_QUEUE` may select another queue with that prefix and a simple identifier. Keep the queue selection unchanged across restart. The launcher sends interactive background work to that queue and its worker consumes only that queue. It registers the native background callbacks without global scheduler/collector task imports and refuses unexpected periodic registration.

Original task and queue records remain in PostgreSQL. Every new native background launch, including a preview without a caller request key, now stores its native queue job ID. Queued work can run when the worker starts again. A completed preview remains readable and does not automatically save a valuation, scenario or report. Accepted snapshots, financial saving and sharing remain explicit human actions.

An already running task killed during execution is different from queued work. Use the owner/operator interruption and cancellation controls in the [recovery runbook](INVESTMENT_RECOVERY_RUNBOOK.md); restarting the launcher does not resume an old workflow checkpoint or declare a stalled queue job dead. This launcher starts no global scheduler, source collector or external delivery worker. Automatic monitoring remains a separately configured operational capability.

## Actual rehearsal

[Acceptance evidence](INVESTMENT_LOCAL_RUNTIME_ACCEPTANCE.json) records a separate database cloned from the previously verified restore, copied asset stores, and an additive upgrade to `0057_workflow_measurements` on that copy. The launcher ran on ports 8012/5188. An actual API preview completed through its dedicated native queue. After a clean stop, another preview remained queued in PostgreSQL with its job ID; restart completed that same task. A fresh API preview also retained its native job ID and completed. The original completed result stayed readable and the visible financial-report count stayed unchanged.

Exactly three new `bg.run` queue jobs were created; no scheduler, collector or delivery jobs were dispatched. Stopping the idle rehearsal worker made the supervisor stop its API/UI and exit nonzero. Both rehearsal ports were free afterward. Eight actual CLI checks rejected absent/mismatched/nonlocal databases, a missing store, a global queue, occupied/privileged ports and an older migration head. Connection URLs were not exposed by the rejection output.

The original preview and verified restore remained intact; the rehearsal processes are stopped. This establishes local launcher behavior, not an installed unattended service, a coordinated recovery-point objective or manager acceptance. No unit tests were added or run.

## Current pilot handover

After the separate-copy rehearsal, the actual isolated BIT pilot was handed over on its original ports. No background tasks or chat turns were active. The two identified old process groups stopped, then `/private/tmp/fundthesia-local-native-cutover-20261117` captured and independently verified 178 database relations plus the local stores at migration `0057_workflow_measurements`. The launcher started with its previously empty dedicated queue. A private preview of the real BIT disclosure completed through a succeeded native job; accepted snapshot, decision, valuation, scenario and report counts remained unchanged. Workspace revision 7/settings and three original report hashes matched. Browser inspection retained all ten disclosed positions and 56.1%/43.9% coverage. The launcher leaves automatic monitoring, collectors and external delivery disabled. See `INVESTMENT_LOCAL_CUTOVER_ACCEPTANCE.json`.

## Explicit comparison FX migration (17 November)

The running main pilot is at `0060_comparison_fx`. Its stopped pre-migration backup is `/private/tmp/fundthesia-before-comparison-fx-main-20261117`; database and local asset manifests were verified. The migration adds a blank conversion identity to earlier comparisons and keeps their results/timestamps unchanged. New cited FX selections retain separate immutable results. Downgrade refuses to discard any FX selections; use data-preserving disable/re-enable or the coordinated restore procedure rather than deleting financial history. See `INVESTMENT_COMPARISON_FX_ACCEPTANCE.json`.
