"""Alembic environment: Base.metadata is the source of truth.

API and worker may start together; a Postgres advisory lock serialises migrations.
"""

from __future__ import annotations

import os
from logging.config import fileConfig

from sqlalchemy import create_engine, pool, text

from alembic import context

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

import db.all_models  # noqa: E402,F401
from db.base import Base, _sqlalchemy_url  # noqa: E402

target_metadata = Base.metadata
EXTERNAL_TABLE_PREFIXES = ("procrastinate_",)
MIGRATION_LOCK_ID = 74_2026_14


def _url() -> str:
    url = os.getenv("ALEMBIC_DATABASE_URL")
    if not url:
        from settings import DATABASE_URL

        url = DATABASE_URL
    return _sqlalchemy_url(url)


def include_object(obj, name, type_, reflected, compare_to):
    if type_ == "table" and name and name.startswith(EXTERNAL_TABLE_PREFIXES):
        return False
    if type_ == "table" and reflected and compare_to is None:
        return False
    return True


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True,
                      include_object=include_object, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        connection.execute(text("select pg_advisory_lock(:id)"), {"id": MIGRATION_LOCK_ID})
        connection.commit()
        try:
            context.configure(connection=connection, target_metadata=target_metadata,
                              include_object=include_object, compare_type=True)
            with context.begin_transaction():
                context.run_migrations()
        finally:
            connection.execute(text("select pg_advisory_unlock(:id)"), {"id": MIGRATION_LOCK_ID})
            connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
