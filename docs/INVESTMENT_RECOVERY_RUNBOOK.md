# Investment data backup and isolated recovery

`scripts/investment-backup.py` backs up an explicitly selected PostgreSQL database and its two local file stores. It never falls back to the application's default database. It never creates/drops databases, cleans a target, changes a running application's connection, or starts workers. Use the backend Python environment with SQLAlchemy/psycopg, and PostgreSQL clients matching the server's major version. This workflow supports local file stores; S3/versioned-object recovery requires its own procedure.

## Before a release backup

1. Identify the source database, migration head, release code and all configured stores. Set `DATABASE_URL`, `BLOB_BACKEND=local`, absolute `BLOB_DIR` and absolute `DATA_ROOT` explicitly. Keep credentials out of command arguments, shared logs and committed files. The backup contains private records and must stay in restricted storage; checksums detect corruption, not an untrusted origin.
2. Coordinate a writer/retention pause for a release recovery point: imports, human writes, cron/maintenance, workers, dispatchers and file cleanup. An exported MVCC snapshot coordinates the database dump and table fingerprints. File stores and PostgreSQL sequences are outside MVCC; an online backup alone cannot establish a single database/filesystem recovery instant. The command detects sequence movement during the dump and verifies every archived byte, but it cannot replace writer coordination or the restored-service checks below.
3. Reserve a new absolute backup directory outside both source stores, with an existing parent. The command creates it with owner-only permissions and refuses an existing output directory. Retain source code, deployment settings, secret references and external delivery configuration through the deployment's separate protected release process; this data command does not export secrets or provision infrastructure.

From the checkout root, using the backend environment:

```sh
python scripts/investment-backup.py create \
  --expected-database YOUR_EXPLICIT_SOURCE_DATABASE \
  --directory /absolute/protected/new-backup-directory \
  --pg-dump /absolute/path/to/matching/pg_dump

python scripts/investment-backup.py verify \
  --directory /absolute/protected/new-backup-directory
```

A complete backup has `manifest.json`, `database.dump`, `blobs.tar.gz` and `files.tar.gz`. The manifest contains migration-table data fingerprints, all non-system relation fingerprints and archive/file checksums, without row contents or connection credentials. Logical sequence values include `last_value` and `is_called`; PostgreSQL's physical WAL `log_cnt` is intentionally excluded because restore resets it. A failed attempt may leave a partial directory: do not treat it as complete or reuse it. A complete manifest and a successful independent `verify` are necessary before restoring.

## Restore rehearsal

1. Provision a new empty database through the environment's administration process. Give it a different name from the source, even on another server. Do not point the preview or production application at it. Select matching PostgreSQL client/server major versions; major-version upgrades require a separate migration rehearsal.
2. Set `RESTORE_DATABASE_URL` explicitly to that target. Leave all application processes, cron and workers disconnected. A backup includes jobs, notifications and dispatch state: starting them in a rehearsal could deliver work again. Use isolated delivery credentials/endpoints in any later application-level exercise.
3. Choose a new absolute asset directory with an existing parent. The restore refuses an existing asset root, a source database name, a connected database that differs from the expected name, or a target containing non-system relations.

```sh
python scripts/investment-backup.py restore \
  --expected-database YOUR_NEW_REHEARSAL_DATABASE \
  --directory /absolute/protected/new-backup-directory \
  --assets /absolute/protected/new-restored-asset-directory \
  --pg-restore /absolute/path/to/matching/pg_restore
```

Restore uses one PostgreSQL transaction with exit-on-error and no cleanup/overwrite flags. After database restore it compares every relation's logical rows to the backup snapshot, checks the migration head, then extracts regular files into `blobs/` and `files/` beneath the new asset root. It rejects absolute/traversal paths, links, special files, duplicates, missing members and content mismatches. Owner-only permissions apply to restored files. The database transaction does not include file extraction or post-restore verification: a later failure can leave a populated target and partial assets. Keep that target disconnected, investigate it and provision a fresh target for another attempt. Do not bypass the empty-target guard.

Success produces `restore-verification.json`. Before accepting recovery, use a process scoped only to the restored database and restored `BLOB_DIR`/`DATA_ROOT` to verify:

- Stored reports, frozen input/body hashes, numeric provenance, Markdown export and retained legacy render versions.
- Accepted portfolio snapshots, original import bytes and source evidence availability.
- Saved valuation/scenario integrity, exact financial values and partial-coverage qualifications.
- Private owner isolation and representative workspace/member/source restrictions.
- Any deployment-specific external objects, jobs, delivery, credentials and recovery objectives.

Do not run a global worker or switch application traffic as part of these read checks. Measure recovery time and actual recovery-point loss in the intended environment; the local rehearsal below does not establish either SLA.

## Migration, enablement and rollback

Record the restored migration head and compare it with the intended release. Rehearse newer migrations on a separate recovery copy, preserve the pre-migration backup and check historical rows/frozen outputs after upgrade. Never downgrade by deleting investment tables or rewriting accepted records.

Enable the selected workspace capabilities and methods through versioned configuration only after recovery and shadow comparison pass for the pilot's permitted data. For rollback, disable new investment entry points and the relevant automatic processing/dispatch through the intended environment's operational controls. Preserve accepted imports, immutable snapshots, decisions, publications, calculations and reports. Configuration does not by itself stop a process already executing: coordinate dispatch shutdown and in-flight work recovery explicitly. Traffic cutover, worker restart and delivery reconciliation require the environment's deployment procedure and evidence; this script performs none of them.

## Verified workspace configuration rollback

`INVESTMENT_LOCAL_ROLLBACK_ACCEPTANCE.json` records the disable/re-enable sequence in an existing labelled sample workspace in the selected local database. It first explicitly configured Portfolio, model methods and an investment research focus, then accepted a partial snapshot, recorded a private no-action decision and saved a selected frozen report.

To disable new investment entry points, publish a new configuration revision with Portfolio disabled, valuation templates empty and `investments.maintenance` absent from `runtime.periodic_tasks`. Keep the other product section names and capabilities according to the intended access policy. This is a new configuration revision, not an Alembic downgrade. New Portfolio reads and decision/report write retries were denied; an actual background tool invocation with the earlier enabled pin was denied by the current configuration. A trusted maintenance sweep did not create an evaluation.

Reports is a separate capability. With Reports still enabled, an already saved report remained available under its current owner, audience and source checks. Do not promise that disabling Portfolio retracts saved publications or revokes access to frozen report content. Disable Reports separately if that destination must also be unavailable; record/source rights remain independently enforced.

Publishing the same explicit investment configuration again restored the original snapshot and decision IDs and the same frozen report body, inputs and content hash. Acceptance and save retries returned their original records, not duplicates. Snapshot/decision fingerprints and all retained configuration hashes matched. The sample workspace was finally restored to its own original neutral settings through another revision; the real BIT workspace remained on revision 7 with identical settings. The first generic focus correctly rejected investment reporting; the rehearsal resumed its existing records after explicitly configuring fund research. A fixture expectation that all saved reports would disappear was corrected to the independent Reports capability policy. No data was deleted or schema downgraded.

This verifies data preservation and current/pinned entry-point controls. It does not stop an already executing process, establish a coordinated recovery point or replace the process-crash and delivery procedures above.

## Recorded local rehearsal

`INVESTMENT_RECOVERY_ACCEPTANCE.json` records a development PostgreSQL 16 rehearsal from `fundthesia_investments_dev_20261116` to a separately named database. All 167 table fingerprints and seven logical sequence states matched, with 19,518 fingerprinted rows including sequence states. All 52 files matched. Restored services checked two pilot reports and an older report, the saved valuation/scenarios, 31 original CSV imports, the 5,000-position snapshot and private report isolation. No application/worker was started on the restored database; the preview stayed on its existing source.

The rehearsal exposed two corrected issues: host client version 17 generated settings incompatible with server 16, and sequence WAL bookkeeping differed after restore. The final command requires matching major versions and fingerprints logical sequence state. The first service-check fixture compared decimal strings with different trailing-zero formatting; decimal value comparison corrected that fixture without changing financial data. Failed attempts and their separate targets were retained, not overwritten. Local use of PostgreSQL 16 tools went through a temporary adapter into the already-running PostgreSQL container; production operators should select installed matching native clients.

This is local recovery evidence. Intended-environment recovery, coordinated writer shutdown, process-crash/delivery recovery, cutover and measured recovery objectives remain release work.

## Interrupted local portfolio reconciliation

The operator console exposes **Recover interrupted reconciliation** when an owned running import passes its execution deadline plus a 60-second grace. The API action is `POST /intel/portfolio/import-jobs/{task_id}/recover-interrupted` (live view only). Current and original operator grants are rechecked. It refuses a row currently being committed or changed, rather than waiting behind that transaction.

The action fences the old commit attempt and retains that task, queue-job reference, source bytes, selection, clock and configuration pins. It dispatches a replacement with current rights narrowed by the retained principal. Concurrent/repeated recovery calls reuse one replacement request key; a dispatch failure can be retried with the same action. The replacement reconciles the original bytes and original import idempotency key. It never accepts a snapshot. The console follows the replacement task and opens the normal reconciliation preview for explicit acceptance.

A passed deadline is not proof of worker death. A late old attempt cannot commit because its token no longer matches. The action does not kill processes or rewrite queue-job status. Operators must use the queue runtime’s own stalled-worker procedure after establishing process state; do not blindly retry a job or delete its history. Cancel-requested tasks are deliberately not restarted by this action; use the cancellation finalization procedure below. Preview-workflow process recovery remains a separate release check.

`INVESTMENT_IMPORT_CRASH_RECOVERY_ACCEPTANCE.json` records an actual isolated PostgreSQL worker killed with SIGKILL after entering reconciliation, before stage commit. The rehearsal used a one-second task timeout and waited its real additional 60-second grace without backdating timestamps. Early recovery was denied; concurrent recovery calls produced one native replacement job, which staged exactly one import and zero accepted snapshots. The stale attempt failed its commit guard. API retries returned the same replacement; terminal, historical and unauthorized recovery were denied. Only the dedicated confirmed-dead original queue job was subsequently marked failed, preserving its record. No global worker, scheduler or collector was started.

## Finish an interrupted reconciliation cancellation

When an owned reconciliation remains `cancel_requested` beyond its execution deadline plus the same 60-second grace, the console exposes **Finish interrupted cancellation**. The live operator API is `POST /intel/portfolio/import-jobs/{task_id}/finalize-cancellation`. This checks both current and original operator grants and refuses an actively changing/committing task with a conflict response.

Finalization rotates the old attempt fence and sets terminal `cancelled` status while retaining the original cancellation request, task, source and queue-job reference. It stores no result, starts no replacement and cannot accept a snapshot. Retrying the same finalized cancellation is idempotent. Successful, queued and non-cancel-requested work cannot be finalized through this endpoint. Worker/queue bookkeeping still requires its own runtime procedure after process state is established.

`INVESTMENT_IMPORT_CANCELLATION_ACCEPTANCE.json` records a second real isolated PostgreSQL worker crash followed by a human cancellation request. The rehearsal waited the real one-second task timeout plus 60-second grace without backdating timestamps. Early, locked, historical and unauthorized finalization were denied. After the deadline, the API finalized the original task as cancelled, and retries retained the same state. No stage, accepted snapshot, replacement task or additional queue job was created. The confirmed-dead dedicated queue job was subsequently marked failed without deletion. The previous successful recovery remained idempotent after the shared lock/authority helper was introduced. Operator UI code was built but not exercised through the analyst browser identity.

## Interrupted private investment previews

Owner-writable valuation, scenario and report previews expose **Restart interrupted preview** after their execution deadline plus 60-second grace. The live action is `POST /intel/investments/workflow-previews/tasks/{task_id}/restart-interrupted`. It rechecks current and original authority, pack access and current source/input eligibility before changing the original task. It preserves the original selection, clock and configuration pins.

Recovery locks the workflow before its background task, matching the commit-guard order, and refuses active row changes with a conflict response. It fences the old parent and closes unfinished workflow/step state atomically, retaining prior evidence and completed steps. One stable recovery request key dispatches a replacement private calculation; concurrent/repeated calls reuse it. This starts a new calculation from the retained selection, not a continuation of the old checkpoint. A dispatch failure can be retried through the original recovery action. Current permissions and input consistency are rechecked by execution and display. Saving/approval remain separate human actions.

For an expired `cancel_requested` preview, **Finish interrupted cancellation** invokes `POST /intel/investments/workflow-previews/tasks/{task_id}/finalize-cancellation`. This closes the original cancellation without replacement work and supports idempotent retry. Recovery, cancellation finalization and direct task cancellation reject historical `as_of` writes.

`INVESTMENT_PREVIEW_CRASH_RECOVERY_ACCEPTANCE.json` records one native worker killed after two sample previews froze their inputs. The report was restarted once under concurrent requests; the cancelled valuation was finalized without replacement. Real deadlines were observed without timestamp backdating. Original frozen-artifact hashes remained unchanged, old workflows/steps closed, replacement numeric checks passed and financial-record counts stayed unchanged. Browser inspection clicked report restart, followed the replacement URL and restored the original selection for exact review without saving. Only the two SIGKILL-confirmed dead queue jobs were subsequently marked failed through the queue manager, preserving their records. This does not establish unattended supervisor/queue/delivery recovery or maximum-load behavior.

## Reproducible local process startup

Use [the local runtime launcher](INVESTMENT_LOCAL_RUNTIME.md) for an explicit database/store selection and an isolated native interactive queue. Its foreground supervisor verifies ports and health, observes child exits and cleans up only owned process groups. Actual stop, queued persistence, restart and worker-exit cleanup are recorded in `INVESTMENT_LOCAL_RUNTIME_ACCEPTANCE.json`. It starts no global scheduler/collector/delivery and does not resume a killed running checkpoint. The original browser preview was not replaced in that rehearsal.

## Queued work denied before execution

If retained execution authority is revoked before a new linked native background job starts, the worker rejects execution and closes only that task’s matching owner/workspace/job lifecycle metadata. The task becomes failed with a generic access-change explanation, without private payload access, workflow artifacts or notifications. Its queue job remains a retained failure. Restoring access does not restart it automatically; review the current inputs and deliberately create a new task. Already running workflows continue to use their existing commit fences and interruption controls. Legacy tasks without a verifiable native job reference are not rewritten by this finalizer. Actual native denied/control evidence is `INVESTMENT_QUEUED_AUTHORITY_ACCEPTANCE.json`.

## Current access for retained task files

Retained task summaries and mounted private investment evidence keep current source rights even after successful computation. The general task REST reader, `bg_output` and DataBackend task/evidence files recheck the investment artifact ancestry. A missing file/output after source withdrawal is an access result, not evidence that the retained bytes were deleted. Do not bypass the application boundary by redistributing physical task files. Recreated reader functions also recheck current access before releasing content. Actual native and REST/tool/mount evidence is `INVESTMENT_TASK_FILE_RETENTION_ACCEPTANCE.json`.
