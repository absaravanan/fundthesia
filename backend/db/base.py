"""SQLAlchemy base, engine and session. Replaces ather's 1,250-line ``cruds/db.py``."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from db.workspace import WorkspaceSession
from settings import DATABASE_URL


class Base(DeclarativeBase):
    pass


def _sqlalchemy_url(url: str) -> str:
    # Accept plain libpq URLs and psycopg2-style ones; we ship psycopg 3 only.
    for old in ("postgresql+psycopg2://", "postgres://"):
        if url.startswith(old):
            return "postgresql+psycopg://" + url[len(old):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


engine = create_engine(_sqlalchemy_url(DATABASE_URL), pool_pre_ping=True, pool_size=10, max_overflow=10,
                       connect_args={"options": "-c timezone=UTC"})
SessionLocal = sessionmaker(class_=WorkspaceSession, autocommit=False, autoflush=False, bind=engine, expire_on_commit=False)


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
