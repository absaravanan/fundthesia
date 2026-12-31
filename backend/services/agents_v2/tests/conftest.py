import pytest
from langgraph.checkpoint.memory import InMemorySaver

import settings
from services.agents_v2 import runner
from services.config.import_export import import_pack
from tests.helpers import seed_profiles

RUNTIME_DIRS = ("agents", "skills", "blocks", "sources", "rules", "presets")


def import_subset(db, tmp_path, dirs=RUNTIME_DIRS):
    """Import only the frontier config kinds a runtime test needs (the full seed is slow on a busy test DB)."""
    src = settings.PACKS_DIR / "frontier"
    dst = tmp_path / "frontier"
    dst.mkdir(exist_ok=True)
    if not (dst / "pack.yaml").exists():
        (dst / "pack.yaml").symlink_to(src / "pack.yaml")
    for d in dirs:
        if not (dst / d).exists():
            (dst / d).symlink_to(src / d)
    return import_pack(db, dst, pack="frontier")


@pytest.fixture
def frontier(db, monkeypatch, tmp_path):
    """Profiles + the frontier runtime config (no register), an in-memory checkpointer, a clean Postgres store."""
    monkeypatch.setenv("EMBED_BACKEND", "hash")
    seed_profiles(db)
    import_subset(db, tmp_path)
    db.commit()
    runner.set_checkpointer(InMemorySaver())
    clean_store()
    yield db
    runner.set_checkpointer(None)
    clean_store()


def clean_store():
    import psycopg

    from services.agents_v2 import memory
    from services.workflow.engine import _pg_url

    with memory.postgres_store():
        pass  # tables exist
    with psycopg.connect(_pg_url(), autocommit=True) as conn:
        conn.execute("delete from store")


@pytest.fixture
def no_network(monkeypatch):
    """Any socket to a non-local host fails (tools must turn that into a typed ToolError)."""
    import socket

    real_connect, real_gai = socket.socket.connect, socket.getaddrinfo
    local = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}

    def connect(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if isinstance(host, str) and host not in local and not host.startswith("/"):
            raise OSError(f"network disabled in tests ({host})")
        return real_connect(self, address)

    def gai(host, *a, **kw):
        if host not in local and host is not None:
            raise OSError(f"network disabled in tests ({host})")
        return real_gai(host, *a, **kw)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", gai)
    yield
