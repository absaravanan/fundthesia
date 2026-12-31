#!/usr/bin/env python3
"""Background worker: Procrastinate queues for schedules, connector syncs and pipeline stages.

    uv run python worker.py                      # all queues
    WORKER_QUEUES=connectors uv run python worker.py
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("worker")


async def main() -> None:
    from infra.jobs.app import QUEUES, app
    from services.agents_v2 import memory

    memory.initialize()

    queues = [q.strip() for q in os.getenv("WORKER_QUEUES", ",".join(QUEUES)).split(",") if q.strip()]
    concurrency = int(os.getenv("WORKER_CONCURRENCY", "4"))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # pragma: no cover - windows
            pass

    async with app.open_async():
        app.perform_import_paths()
        if os.getenv("WORKER_PERIODIC_ENABLED", "1").lower() in ("0", "false", "no"):
            app.periodic_registry.periodic_tasks.clear()
            logger.info("Periodic scheduling disabled; only queued on-demand work will run")
        logger.info("Worker starting: queues=%s concurrency=%s", queues, concurrency)
        worker = asyncio.create_task(
            app.run_worker_async(
                queues=queues,
                concurrency=concurrency,
                name=os.getenv("HOSTNAME_WORKER", "frontier-worker"),
                install_signal_handlers=False,
                shutdown_graceful_timeout=float(os.getenv("WORKER_SHUTDOWN_TIMEOUT_S", "60")),
            )
        )
        stop_waiter = asyncio.create_task(stop.wait())
        done, _ = await asyncio.wait((worker, stop_waiter), return_when=asyncio.FIRST_COMPLETED)
        if worker in done:
            stop_waiter.cancel()
            await worker  # surface startup/connection failures so the process supervisor can restart it
            return
        logger.info("Stopping worker (waiting for running jobs)...")
        worker.cancel()
        try:
            await asyncio.wait_for(worker, timeout=float(os.getenv("WORKER_SHUTDOWN_TIMEOUT_S", "60")))
        except (TimeoutError, asyncio.CancelledError):
            pass


def migrate() -> None:
    from alembic.config import Config

    from alembic import command

    here = os.path.dirname(os.path.abspath(__file__))
    command.upgrade(Config(os.path.join(here, "alembic.ini")), "head")


if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    if os.getenv("WORKER_MIGRATE", "1") == "1":
        migrate()
    asyncio.run(main())
