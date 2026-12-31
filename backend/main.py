"""FastAPI entrypoint: ``uvicorn main:app``."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import settings

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s [%(name)s] %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.getenv("BOOTSTRAP_ON_START", "1") == "1":
        from services.boot import bootstrap

        bootstrap()
    from services.chat import interrupt_orphans

    interrupt_orphans()
    from services.agents_v2 import memory

    memory.initialize()
    yield
    from infra.jobs.app import close

    await close()


app = FastAPI(title="Fundthesia", version="0.2.0", lifespan=lifespan)
from api.investment_errors import install as install_investment_errors  # noqa: E402

install_investment_errors(app)
from api.workspace_context import WorkspaceContextMiddleware  # noqa: E402

app.add_middleware(WorkspaceContextMiddleware)
app.add_middleware(CORSMiddleware, allow_origins=settings.CORS_ORIGINS, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
def health() -> dict:
    from sqlalchemy import text

    from db.base import engine

    with engine.connect() as c:
        c.execute(text("select 1"))
    return {"ok": True}


from api import build_router  # noqa: E402

app.include_router(build_router(), prefix="/api")
