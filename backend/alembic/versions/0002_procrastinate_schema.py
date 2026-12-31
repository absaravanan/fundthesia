"""procrastinate: job-queue schema (tables, types, functions, triggers)

Installs the schema of the pinned Procrastinate version. When Procrastinate is
upgraded, add a revision that runs the new files from
``procrastinate/sql/migrations/`` (``procrastinate schema --migrations-path``).

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-12
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    from procrastinate.schema import SchemaManager

    bind = op.get_bind()
    exists = bind.execute(sa.text("select to_regclass('public.procrastinate_jobs')")).scalar()
    if exists:
        return
    # The schema has $$-quoted function bodies and '%' characters: send it as
    # one script without bind parameters, inside Alembic's transaction.
    # Non-ASCII appears only in SQL comments; strip it so SQL_ASCII databases work.
    schema = SchemaManager.get_schema().encode("ascii", "ignore").decode("ascii")
    # Raw DBAPI cursor on Alembic's connection (same transaction): no
    # parameter interpolation, so '%' in the SQL is left alone.
    with bind.connection.dbapi_connection.cursor() as cur:
        cur.execute(schema)


def downgrade() -> None:
    op.execute(
        """
        DO $$
        DECLARE r record;
        BEGIN
          FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename LIKE 'procrastinate_%' LOOP
            EXECUTE format('DROP TABLE IF EXISTS %I CASCADE', r.tablename);
          END LOOP;
          FOR r IN SELECT p.oid::regprocedure AS sig FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                   WHERE n.nspname = 'public' AND p.proname LIKE 'procrastinate_%' LOOP
            EXECUTE format('DROP FUNCTION IF EXISTS %s CASCADE', r.sig);
          END LOOP;
          -- enum types and standalone composite types (not table row types)
          FOR r IN SELECT t.typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
                   LEFT JOIN pg_class c ON c.oid = t.typrelid
                   WHERE n.nspname = 'public' AND t.typname LIKE 'procrastinate_%'
                     AND (t.typtype = 'e' OR (t.typtype = 'c' AND c.relkind = 'c')) LOOP
            EXECUTE format('DROP TYPE IF EXISTS %I CASCADE', r.typname);
          END LOOP;
        END $$;
        """
    )
