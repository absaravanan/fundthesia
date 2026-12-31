"""Process settings, read from the environment (``.env`` via docker compose or the Makefile).

Everything has a default that works for ``make test`` and the offline demo, so a
fresh clone runs with no API key.
"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # repo root
BACKEND = Path(__file__).resolve().parent


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default)


DATABASE_URL = _env("DATABASE_URL", "postgresql+psycopg://frontier:frontier@127.0.0.1:5434/frontier")
REDIS_URL = _env("REDIS_URL") or None
JWT_SECRET_KEY = _env("JWT_SECRET_KEY", "frontier-intel-dev-secret")

# LLM gateway
LLM_MODE = _env("LLM_MODE", "cache_only")  # live | cache_only
OPENROUTER_API_KEY = _env("OPENROUTER_API_KEY")
OPENROUTER_BASE_URL = _env("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
GLOBAL_BUDGET_USD = float(_env("GLOBAL_BUDGET_USD", "100"))
DAILY_BUDGET_USD = float(_env("DAILY_BUDGET_USD", "5"))

# API
DEMO_USERS_ENABLED = _env("DEMO_USERS_ENABLED", "0").lower() in ("1", "true", "yes")
DEMO_TOKEN = _env("DEMO_TOKEN", "demo")
DEMO_USER_ID = _env("DEMO_USER_ID", "demo-user")
REVIEWER_TOKEN = _env("REVIEWER_TOKEN", "reviewer")
ADMIN_TOKEN = _env("ADMIN_TOKEN")
CORS_ORIGINS = [o.strip() for o in _env("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()]

# Ops
HEARTBEAT_URL = _env("HEARTBEAT_URL") or None
TIMEZONE = _env("APP_TIMEZONE", "Europe/Berlin")

PACKS_DIR = Path(_env("PACKS_DIR", str(BACKEND / "packs")))
GLOBAL_CONFIG_DIR = BACKEND / "config" / "global"
DATA_ROOT = Path(_env("DATA_ROOT", str(ROOT / "data" / "files")))
BLOB_DIR = Path(_env("BLOB_DIR", str(DATA_ROOT / "blobs")))
S3_ENDPOINT = _env("S3_ENDPOINT") or None  # MinIO in compose `full`; local volume otherwise
S3_BUCKET = _env("S3_BUCKET", "frontier-raw")


def configure_runtime_environment() -> None:
    """Hook kept for parity with the ather worker; nothing to do here."""
    return None
