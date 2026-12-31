"""Root test configuration.

Tests that touch Postgres use the ``db`` fixture: the schema is created once per session
in ``TEST_DATABASE_URL`` (default: the compose Postgres on 5434, database ``frontier_test``)
and every table is truncated after each test. Tests without the fixture never connect.
"""

from __future__ import annotations

import os

TEST_DB = os.getenv("TEST_DATABASE_URL", "postgresql+psycopg://frontier:frontier@127.0.0.1:5434/frontier_test")
os.environ["DATABASE_URL"] = TEST_DB
os.environ.setdefault("PLATFORM_TEST_DATABASE_URL", TEST_DB)
os.environ.setdefault("LLM_MODE", "cache_only")
os.environ.setdefault("JOBS_IN_MEMORY", "1")
os.environ.setdefault("CODE_VERSION", "test")
os.environ.setdefault("BLOB_DIR", "/tmp/frontier-intel-test-blobs")

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from tests.conftest import pytest_pyfunc_call  # noqa: E402,F401

_schema_ready = False


def _ensure_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    import db.all_models  # noqa: F401
    from db.base import Base, engine

    with engine.begin() as conn:
        conn.execute(text("create extension if not exists vector"))
        conn.execute(text("drop schema public cascade"))
        conn.execute(text("create schema public"))
        conn.execute(text("create extension if not exists vector"))
    Base.metadata.create_all(engine)
    # Store migrations include concurrent indexes. Complete their DDL before a
    # test opens a long-lived transaction that would block CREATE INDEX.
    from services.agents_v2 import memory
    memory._SETUP_DONE = False
    memory.initialize()
    _schema_ready = True


def truncate_all() -> None:
    from db.base import Base, engine

    names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"truncate {names} restart identity cascade"))
        for t in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            conn.execute(text(f"do $$ begin if to_regclass('{t}') is not null then execute 'truncate {t}'; end if; end $$"))


@pytest.fixture(scope="session", autouse=True)
def _schema():
    """Create the schema once if the test database is reachable (pure unit tests still run without it)."""
    try:
        _ensure_schema()
    except Exception as exc:  # noqa: BLE001
        print(f"[conftest] test database unavailable: {exc}")
    yield


@pytest.fixture
def db():
    _ensure_schema()
    from db.base import SessionLocal

    s = SessionLocal()
    # Production upgrades create the legacy workspace before owned domain rows.
    # Model-only test schemas need the same baseline identity, without domain data.
    from services.workspaces import ensure_frontier
    ensure_frontier(s)
    s.commit()
    try:
        yield s
    finally:
        s.rollback()
        s.close()
        truncate_all()


@pytest.fixture
def fake_llm(monkeypatch):
    """Live mode with a scripted FakeProvider; ``fake_llm.script = fn(req) -> str|dict|ProviderResponse``."""
    from services.llm import gateway
    from services.llm.providers import FakeProvider

    monkeypatch.setenv("LLM_MODE", "live")
    prov = FakeProvider()
    gateway.reset_providers()
    gateway.set_provider("fake", prov)
    yield prov
    gateway.reset_providers()


@pytest.fixture
def strict_judge_family(monkeypatch):
    """Turn on the admin rule that a judge must come from another model family than the writer it checks (the
    shipped policy turns it off to run DeepSeek V4.1 Flash everywhere)."""
    from services.llm import roles

    policy = {**roles.load_policy(), "judge": {"require_distinct_family": True}}
    monkeypatch.setattr(roles, "load_policy", lambda path=None: policy)
    for judge in ("judge_a", "judge_b"):  # code defaults put judges on the writer's family too
        monkeypatch.setitem(roles.DEFAULT_PROFILES, judge, {**roles.DEFAULT_PROFILES[judge], "model": "fake-judge/x"})
