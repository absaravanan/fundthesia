"""The Procrastinate app (Postgres-backed job queue) shared by API and worker.

The API process only *defers* jobs; the ``worker`` process runs them
(``python worker.py``). Queues:

* ``scheduler``  – the minute tick and schedule runs
* ``connectors`` – connector syncs (I/O bound, rate limited)
* ``pipelines``  – workflow preset runs (LLM bound)
* ``agents``     – agent runs, deep dives, register agent
* ``ml``         – feature and embedding jobs
* ``evals``      – eval suites and replays
* ``bg``         – background tasks (bg_spawn)
* ``default``    – everything else
"""

from __future__ import annotations

import os

import procrastinate

QUEUES = ("scheduler", "connectors", "pipelines", "agents", "ml", "evals", "bg", "default", "interactive")

# Modules that declare tasks; the worker imports them so every task is known.
TASK_MODULES = [
    "infra.jobs.builtin",
    "infra.jobs.dataplane",
    "infra.scheduler.tasks",
    "infra.scheduler.tick",
    "infra.connectors.tasks",
    "services.workflow.tasks",
    "services.background.tasks",
    "services.ops.jobs",
    "services.insights.products.jobs",
    "services.insights.jobs",
    "services.investments.jobs",
]


def _conninfo() -> str:
    url = os.getenv("JOBS_DATABASE_URL")
    if not url:
        from settings import DATABASE_URL

        url = DATABASE_URL
    # psycopg wants a libpq URL, not a SQLAlchemy one.
    return url.replace("postgresql+psycopg2://", "postgresql://").replace("postgresql+psycopg://", "postgresql://")


def _make_connector():
    if os.getenv("JOBS_IN_MEMORY") == "1":
        from procrastinate.testing import InMemoryConnector

        return InMemoryConnector()
    return procrastinate.PsycopgConnector(
        conninfo=_conninfo(),
        min_size=1,
        max_size=int(os.getenv("JOBS_DB_POOL_SIZE", "5")),
    )


app = procrastinate.App(connector=_make_connector(), import_paths=TASK_MODULES)

_opened = False


async def ensure_open() -> procrastinate.App:
    """Open the app's connection pool once (API process: on first defer)."""
    global _opened
    if not _opened:
        await app.open_async()
        _opened = True
    return app


async def close() -> None:
    global _opened
    if _opened:
        await app.close_async()
        _opened = False
