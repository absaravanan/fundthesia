"""Database connections: catalog (tables, columns, keys, row estimates) and
incremental reads.

* ``postgres``  — native, async (psycopg 3), richest metadata
* ``sql``       — any SQLAlchemy URL whose driver is installed (MySQL,
                  Snowflake, SQL Server, SQLite, ...); catalog via the inspector

Discovery is the "cataloging" step: each table becomes a stream with column
metadata, a JSON schema, primary key, row estimate and comments. Reads are
opt-in per stream: incremental when a cursor column is set (e.g.
``updated_at`` or an increasing id), else a capped full refresh.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from infra.connectors.base import (
    Category,
    ChangeBatch,
    CheckResult,
    ConnectorError,
    ConnectorSpec,
    DiscoveredStream,
    ErrorClass,
    Item,
    RawRecord,
    SourceConnector,
    as_list,
    parse_datetime,
    stable_hash,
)
from infra.connectors.registry import register

_PG_TO_JSON = {
    "integer": "integer", "bigint": "integer", "smallint": "integer",
    "numeric": "number", "real": "number", "double precision": "number",
    "boolean": "boolean", "json": "object", "jsonb": "object", "ARRAY": "array",
}


def json_type(sql_type: str) -> str:
    t = (sql_type or "").lower()
    for key, value in _PG_TO_JSON.items():
        if t.startswith(key.lower()):
            return value
    if any(x in t for x in ("int",)):
        return "integer"
    if any(x in t for x in ("float", "double", "decimal", "numeric", "real")):
        return "number"
    if "bool" in t:
        return "boolean"
    return "string"


def schema_for(columns: list[dict[str, Any]]) -> dict[str, Any]:
    props = {}
    for c in columns:
        entry: dict[str, Any] = {"type": [json_type(c["type"]), "null"] if c.get("nullable") else json_type(c["type"])}
        if "timestamp" in c["type"].lower() or c["type"].lower() in ("date", "datetime"):
            entry["format"] = "date-time" if "time" in c["type"].lower() else "date"
        if c.get("comment"):
            entry["description"] = c["comment"]
        props[c["name"]] = entry
    return {"type": "object", "properties": props}


def guess_cursor(columns: list[dict[str, Any]]) -> str | None:
    names = [c["name"] for c in columns]
    for candidate in ("updated_at", "modified_at", "last_modified", "updated", "created_at", "inserted_at"):
        if candidate in names:
            return candidate
    return None


def jsonable(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<{len(bytes(value))} bytes>"
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    return value


_COMMON_PROPS = {
    "schemas": {
        "type": "array", "items": {"type": "string"}, "title": "Schemas",
        "description": "Schemas to catalog (empty = all non-system schemas).",
    },
    "table_pattern": {"type": "string", "title": "Table name regex", "description": "Only catalog matching tables.", "default": ""},
    "batch_size": {"type": "integer", "title": "Rows per batch", "default": 500},
    "max_rows_full_refresh": {
        "type": "integer", "title": "Max rows (full refresh)",
        "description": "Cap for streams without a cursor column.", "default": 5000,
    },
    "title_column": {"type": "string", "title": "Title column", "description": "Column used as the item title (optional)."},
}


class _DbBase(SourceConnector):
    def _match(self, table: str) -> bool:
        pattern = self.config.get("table_pattern")
        return not pattern or re.search(pattern, table) is not None

    def normalize(self, record: RawRecord) -> list[Item]:
        row = record.payload.get("row") or {}
        title_col = self.config.get("title_column")
        title = str(row.get(title_col)) if title_col and row.get(title_col) is not None else record.external_id
        cursor_field = record.payload.get("cursor_field")
        published = parse_datetime(row.get(cursor_field)) if cursor_field else None
        return [
            Item(
                kind="record",
                external_id=record.external_id,
                title=title,
                text=None,
                published_at=published,
                meta={"table": record.stream, "row": row},
            )
        ]


# ---------------------------------------------------------------------------
# Postgres (native)
# ---------------------------------------------------------------------------


@register
class PostgresConnector(_DbBase):
    spec = ConnectorSpec(
        type="postgres",
        name="PostgreSQL",
        category=Category.DATABASE,
        description="Catalog a Postgres database (tables, columns, keys, row estimates, comments) and read selected tables incrementally.",
        config_schema={
            "type": "object",
            "required": ["host", "database", "username"],
            "properties": {
                "host": {"type": "string", "title": "Host"},
                "port": {"type": "integer", "title": "Port", "default": 5432},
                "database": {"type": "string", "title": "Database"},
                "username": {"type": "string", "title": "Username"},
                "password": {"type": "string", "title": "Password", "secret": True},
                "sslmode": {
                    "type": "string", "title": "SSL mode",
                    "enum": ["disable", "allow", "prefer", "require", "verify-ca", "verify-full"], "default": "prefer",
                },
                **_COMMON_PROPS,
            },
        },
        auth="basic",
        cursor="timestamp",
        status="stable",
        icon="database",
        docs_url="https://www.postgresql.org/docs/current/information-schema.html",
    )

    def _conninfo(self) -> dict[str, Any]:
        return {
            "host": self.config.get("host"),
            "port": int(self.config.get("port") or 5432),
            "dbname": self.config.get("database"),
            "user": self.config.get("username"),
            "password": self.secrets.get("password"),
            "sslmode": self.config.get("sslmode") or "prefer",
            "connect_timeout": 10,
            "options": "-c default_transaction_read_only=on -c statement_timeout=60000",
        }

    async def _connect(self):
        import psycopg
        from psycopg.rows import dict_row

        try:
            return await psycopg.AsyncConnection.connect(**self._conninfo(), row_factory=dict_row, autocommit=True)
        except psycopg.OperationalError as exc:
            msg = str(exc)
            cls = ErrorClass.AUTH if "password" in msg or "authentication" in msg else ErrorClass.RETRYABLE
            raise ConnectorError(msg.strip(), cls) from exc

    async def check(self) -> CheckResult:
        async with await self._connect() as conn:
            row = await (await conn.execute("select version() as v, current_database() as db")).fetchone()
        return CheckResult(ok=True, message=row["v"].split(",")[0], details={"database": row["db"]})

    async def discover(self) -> list[DiscoveredStream]:
        schemas = as_list(self.config.get("schemas"))
        async with await self._connect() as conn:
            tables = await (
                await conn.execute(
                    """
                    select n.nspname as schema, c.relname as table, c.relkind as kind,
                           greatest(c.reltuples, 0)::bigint as row_estimate,
                           pg_total_relation_size(c.oid) as size_bytes,
                           obj_description(c.oid) as comment
                    from pg_class c join pg_namespace n on n.oid = c.relnamespace
                    where c.relkind in ('r','v','m','p')
                      and n.nspname not in ('pg_catalog','information_schema')
                      and n.nspname not like 'pg_toast%%'
                      and (cardinality(%s::text[]) = 0 or n.nspname = any(%s::text[]))
                    order by 1, 2
                    """,
                    (schemas, schemas),
                )
            ).fetchall()
            cols = await (
                await conn.execute(
                    """
                    select c.table_schema as schema, c.table_name as table, c.column_name as name,
                           c.data_type as type, c.is_nullable = 'YES' as nullable, c.column_default as default,
                           col_description((quote_ident(c.table_schema)||'.'||quote_ident(c.table_name))::regclass,
                                           c.ordinal_position) as comment
                    from information_schema.columns c
                    where c.table_schema not in ('pg_catalog','information_schema')
                    order by c.table_schema, c.table_name, c.ordinal_position
                    """
                )
            ).fetchall()
            pks = await (
                await conn.execute(
                    """
                    select tc.table_schema as schema, tc.table_name as table,
                           array_agg(kcu.column_name::text order by kcu.ordinal_position) as cols
                    from information_schema.table_constraints tc
                    join information_schema.key_column_usage kcu
                      on kcu.constraint_name = tc.constraint_name and kcu.table_schema = tc.table_schema
                    where tc.constraint_type = 'PRIMARY KEY'
                    group by 1, 2
                    """
                )
            ).fetchall()
            fks = await (
                await conn.execute(
                    """
                    select tc.table_schema as schema, tc.table_name as table, kcu.column_name as col,
                           ccu.table_schema || '.' || ccu.table_name || '.' || ccu.column_name as ref
                    from information_schema.table_constraints tc
                    join information_schema.key_column_usage kcu
                      on kcu.constraint_name = tc.constraint_name and kcu.table_schema = tc.table_schema
                    join information_schema.constraint_column_usage ccu
                      on ccu.constraint_name = tc.constraint_name
                    where tc.constraint_type = 'FOREIGN KEY'
                    """
                )
            ).fetchall()

        by_table: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for c in cols:
            by_table.setdefault((c["schema"], c["table"]), []).append(
                {"name": c["name"], "type": c["type"], "nullable": c["nullable"], "default": c["default"], "comment": c["comment"]}
            )
        pk_map = {(p["schema"], p["table"]): list(p["cols"]) for p in pks}
        fk_map: dict[tuple[str, str], list[dict[str, str]]] = {}
        for f in fks:
            fk_map.setdefault((f["schema"], f["table"]), []).append({"column": f["col"], "references": f["ref"]})

        out = []
        kinds = {"r": "table", "v": "view", "m": "materialized_view", "p": "partitioned_table"}
        for t in tables:
            key = (t["schema"], t["table"])
            name = f"{t['schema']}.{t['table']}"
            if not self._match(name):
                continue
            columns = by_table.get(key, [])
            cursor = guess_cursor(columns)
            out.append(
                DiscoveredStream(
                    name=name,
                    description=t["comment"] or "",
                    sync_mode="incremental" if cursor else "full_refresh",
                    cursor_field=cursor,
                    primary_key=pk_map.get(key),
                    json_schema=schema_for(columns),
                    metadata={
                        "table_type": kinds.get(t["kind"], t["kind"]),
                        "columns": columns,
                        "row_estimate": int(t["row_estimate"] or 0),
                        "size_bytes": int(t["size_bytes"] or 0),
                        "foreign_keys": fk_map.get(key, []),
                    },
                    # Reading is opt-in: cataloging a DB must not start copying it.
                    enabled=False,
                )
            )
        return out

    async def list_changes(self, stream: str, *, since: datetime | None, cursor: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        from psycopg import sql

        schema, _, table = stream.partition(".")
        # The runtime seeds cursor["cursor_field"] from the catalog (editable in the UI).
        cursor_field = cursor.get("cursor_field")
        batch_size = int(self.config.get("batch_size") or 500)
        async with await self._connect() as conn:
            if not cursor_field:
                cols = await (
                    await conn.execute(
                        "select column_name as name, data_type as type from information_schema.columns where table_schema=%s and table_name=%s",
                        (schema, table),
                    )
                ).fetchall()
                cursor_field = guess_cursor([{"name": c["name"], "type": c["type"]} for c in cols])
            pk = await self._pk(conn, schema, table)
            ident = sql.Identifier(schema, table)
            if cursor_field:
                last = cursor.get("last_value")
                while True:
                    q = sql.SQL("select * from {} {} order by {} asc limit %s").format(
                        ident,
                        sql.SQL("where {} > %s").format(sql.Identifier(cursor_field)) if last is not None else sql.SQL(""),
                        sql.Identifier(cursor_field),
                    )
                    params = (last, batch_size) if last is not None else (batch_size,)
                    rows = await (await conn.execute(q, params)).fetchall()
                    if not rows:
                        return
                    last = jsonable(rows[-1][cursor_field])
                    yield ChangeBatch(
                        records=[self._record(stream, r, pk, cursor_field) for r in rows],
                        cursor={"cursor_field": cursor_field, "last_value": last},
                    )
                    if len(rows) < batch_size:
                        return
            else:
                cap = int(self.config.get("max_rows_full_refresh") or 5000)
                q = sql.SQL("select * from {} limit %s").format(ident)
                rows = await (await conn.execute(q, (cap,))).fetchall()
                for i in range(0, len(rows), batch_size):
                    chunk = rows[i : i + batch_size]
                    yield ChangeBatch(
                        records=[self._record(stream, r, pk, None) for r in chunk],
                        cursor={"mode": "full_refresh", "rows": len(rows)},
                    )

    async def _pk(self, conn, schema: str, table: str) -> list[str]:
        rows = await (
            await conn.execute(
                """select kcu.column_name as c from information_schema.table_constraints tc
                   join information_schema.key_column_usage kcu
                     on kcu.constraint_name = tc.constraint_name and kcu.table_schema = tc.table_schema
                   where tc.constraint_type='PRIMARY KEY' and tc.table_schema=%s and tc.table_name=%s
                   order by kcu.ordinal_position""",
                (schema, table),
            )
        ).fetchall()
        return [r["c"] for r in rows]

    @staticmethod
    def _record(stream: str, row: dict[str, Any], pk: list[str], cursor_field: str | None) -> RawRecord:
        data = jsonable(dict(row))
        ext = ":".join(str(data.get(k)) for k in pk) if pk else stable_hash(data)[:32]
        return RawRecord(stream=stream, external_id=ext, payload={"row": data, "cursor_field": cursor_field})


# ---------------------------------------------------------------------------
# Generic SQLAlchemy URL
# ---------------------------------------------------------------------------


@register
class SqlAlchemyConnector(_DbBase):
    spec = ConnectorSpec(
        type="sql",
        name="SQL database (SQLAlchemy URL)",
        category=Category.DATABASE,
        description=(
            "Any database with an installed SQLAlchemy driver: MySQL, SQL Server, Snowflake, SQLite, ... "
            "Catalogs tables and columns via the inspector and reads selected tables."
        ),
        config_schema={
            "type": "object",
            "required": ["url"],
            "properties": {
                "url": {
                    "type": "string", "title": "SQLAlchemy URL", "secret": True,
                    "description": "e.g. mysql+pymysql://user:pass@host/db or snowflake://user:pass@account/db/schema",
                },
                **_COMMON_PROPS,
            },
        },
        auth="basic",
        cursor="timestamp",
        status="beta",
        icon="database",
        docs_url="https://docs.sqlalchemy.org/en/20/core/engines.html",
    )

    def _engine(self):
        from sqlalchemy import create_engine

        url = self.secrets.get("url") or self.config.get("url")
        if not url:
            raise ConnectorError("url is required", ErrorClass.INVALID)
        try:
            return create_engine(url, pool_pre_ping=True)
        except Exception as exc:  # missing driver / bad url
            raise ConnectorError(f"Cannot create engine: {exc}", ErrorClass.INVALID) from exc

    async def check(self) -> CheckResult:
        def _check():
            from sqlalchemy import text

            engine = self._engine()
            try:
                with engine.connect() as conn:
                    conn.execute(text("select 1"))
                return CheckResult(ok=True, message=f"Connected ({engine.dialect.name})")
            finally:
                engine.dispose()

        return await asyncio.to_thread(_check)

    async def discover(self) -> list[DiscoveredStream]:
        def _discover():
            from sqlalchemy import inspect

            engine = self._engine()
            try:
                insp = inspect(engine)
                schemas = as_list(self.config.get("schemas")) or [None]
                out = []
                for schema in schemas:
                    for table in insp.get_table_names(schema=schema):
                        name = f"{schema}.{table}" if schema else table
                        if not self._match(name):
                            continue
                        columns = [
                            {
                                "name": c["name"],
                                "type": str(c["type"]),
                                "nullable": bool(c.get("nullable", True)),
                                "default": str(c.get("default")) if c.get("default") is not None else None,
                                "comment": c.get("comment"),
                            }
                            for c in insp.get_columns(table, schema=schema)
                        ]
                        pk = (insp.get_pk_constraint(table, schema=schema) or {}).get("constrained_columns") or None
                        fks = [
                            {"column": ",".join(fk["constrained_columns"]), "references": f"{fk.get('referred_schema') or ''}.{fk['referred_table']}.{','.join(fk['referred_columns'])}"}
                            for fk in insp.get_foreign_keys(table, schema=schema)
                        ]
                        try:
                            comment = (insp.get_table_comment(table, schema=schema) or {}).get("text")
                        except NotImplementedError:
                            comment = None
                        cursor = guess_cursor(columns)
                        out.append(
                            DiscoveredStream(
                                name=name,
                                description=comment or "",
                                sync_mode="incremental" if cursor else "full_refresh",
                                cursor_field=cursor,
                                primary_key=pk,
                                json_schema=schema_for(columns),
                                metadata={"table_type": "table", "columns": columns, "foreign_keys": fks, "dialect": engine.dialect.name},
                                enabled=False,
                            )
                        )
                return out
            finally:
                engine.dispose()

        return await asyncio.to_thread(_discover)

    async def list_changes(self, stream: str, *, since: datetime | None, cursor: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        from sqlalchemy import MetaData, Table, select

        batch_size = int(self.config.get("batch_size") or 500)
        schema, _, table = stream.rpartition(".")
        engine = self._engine()
        try:
            tbl = await asyncio.to_thread(Table, table, MetaData(), autoload_with=engine, schema=schema or None)
            columns = [{"name": c.name, "type": str(c.type)} for c in tbl.columns]
            cursor_field = cursor.get("cursor_field") or guess_cursor(columns)
            pk = [c.name for c in tbl.primary_key.columns]
            last = cursor.get("last_value")
            while True:
                q = select(tbl)
                if cursor_field:
                    col = tbl.c[cursor_field]
                    if last is not None:
                        q = q.where(col > last)
                    q = q.order_by(col).limit(batch_size)
                else:
                    q = q.limit(int(self.config.get("max_rows_full_refresh") or 5000))

                def _fetch(query=q):
                    with engine.connect() as conn:
                        return [dict(r._mapping) for r in conn.execute(query)]

                rows = await asyncio.to_thread(_fetch)
                if not rows:
                    return
                if cursor_field:
                    last = jsonable(rows[-1][cursor_field])
                yield ChangeBatch(
                    records=[PostgresConnector._record(stream, r, pk, cursor_field) for r in rows],
                    cursor={"cursor_field": cursor_field, "last_value": last} if cursor_field else {"mode": "full_refresh"},
                )
                if not cursor_field or len(rows) < batch_size:
                    return
        finally:
            engine.dispose()
