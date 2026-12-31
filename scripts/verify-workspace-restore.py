#!/usr/bin/env python3
"""Compare original columns in an untouched restore and its migrated copy.

URLs come from BASELINE_RESTORE_URL and UPGRADED_RESTORE_URL. No content or
credentials are written to the report, only row counts and content hashes.
"""
import argparse
import hashlib
import json
import os

import pgvector.sqlalchemy  # noqa: F401 - register vector reflection with PostgreSQL
from sqlalchemy import create_engine, inspect, text


def fingerprints(connection, table, columns, *, baseline=False):
    quote = connection.dialect.identifier_preparer.quote
    projection = []
    for column in columns:
        value = quote(column)
        if baseline and column == "workspace_id" and table in {"connections", "schedules", "notifications"}:
            value = f"coalesce({value}, 'frontier') AS {quote(column)}"
        projection.append(value)
    where = " WHERE id NOT IN ('gap_migration0017_missing_sources','gap_migration0030_story_privacy')" if table == "coverage_gaps" and not baseline else ""
    sql = f"SELECT to_jsonb(original)::text FROM (SELECT {', '.join(projection)} FROM {quote(table)}{where}) original ORDER BY 1"
    digest = hashlib.sha256()
    count = 0
    for row in connection.execute(text(sql)):
        digest.update(row[0].encode())
        digest.update(b"\n")
        count += 1
    return {"rows": count, "sha256": digest.hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    engines = [create_engine(os.environ[name], connect_args={"options": "-c timezone=UTC"}) for name in ("BASELINE_RESTORE_URL", "UPGRADED_RESTORE_URL")]
    report = {"source_backup": "20261115T204105Z/frontier.dump", "target": "isolated temporary restore databases",
              "expected_changed_tables": ["alembic_version", "workspace_members", "coverage_gaps"],
              "normalized_legacy_columns": ["connections.workspace_id", "schedules.workspace_id", "notifications.workspace_id"], "tables": {}}
    with engines[0].connect() as before, engines[1].connect() as after:
        inspector = inspect(before)
        report["head"] = after.execute(text("select version_num from alembic_version")).scalar_one()
        for table in sorted(inspector.get_table_names()):
            columns = [c["name"] for c in inspector.get_columns(table)]
            original = fingerprints(before, table, columns, baseline=True)
            upgraded = fingerprints(after, table, columns)
            entry = {"before_rows": original["rows"], "after_rows": upgraded["rows"], "original_columns_unchanged": original == upgraded,
                     "before_sha256": original["sha256"], "after_sha256": upgraded["sha256"]}
            if table in {"alembic_version", "workspace_members"}:
                entry["expected_change"] = True
            report["tables"][table] = entry
        report["original_tables_checked"] = len(report["tables"])
        report["checkpoint_owner_bindings"] = after.execute(text("select count(*) from agent_thread_owners")).scalar_one()
        report["historical_evidence_missing_sources"] = after.execute(text("select count(*) from evidence e where source_item_id is not null and not exists(select 1 from items i where i.workspace_id=e.workspace_id and i.item_id=e.source_item_id)")).scalar_one()
        report["migration_coverage_gap_rows"] = after.execute(text("select count(*) from coverage_gaps where id = 'gap_migration0017_missing_sources'")).scalar_one()
        report["quarantined_legacy_stories"] = after.execute(text("select count(*) from stories where run_id='__legacy_ambiguous_private__'")).scalar_one()
        report["quarantined_legacy_job_records"] = {table: after.execute(text(f"select count(*) from {table} where owner_id='__legacy_unattributed__'")).scalar_one() for table in ("dead_letters", "job_idempotency")}
    failures = [table for table, result in report["tables"].items() if not result["original_columns_unchanged"] and not result.get("expected_change")]
    report["unexpected_changes"] = failures
    with open(args.output, "w") as destination:
        json.dump(report, destination, indent=2, sort_keys=True)
        destination.write("\n")
    print(json.dumps({"head": report["head"], "tables_checked": report["original_tables_checked"], "unexpected_changes": failures}))
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
