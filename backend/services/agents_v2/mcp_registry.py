"""MCP registry (client side): MCP servers are ``connections`` with ``category = 'mcp'``, tagged by category with a
read-only flag. Agents discover progressively (``available_categories`` → ``available_tools``) instead of seeing
every server's tools. Seeded: GitHub, Hugging Face, Playwright (browser-service); X registered but off.
Only remote (HTTP/SSE) servers are allowed: stdio MCP is off (security, HARNESS §3.8)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import select

from db.base import SessionLocal
from db.platform_models import Connection
from db.types import new_id

SEEDS = [
    {"name": "GitHub MCP", "slug": "mcp-github", "url": "https://api.githubcopilot.com/mcp/", "categories": ["code"],
     "read_only": True, "enabled": True, "secret_env": "GITHUB_TOKEN"},
    {"name": "Hugging Face MCP", "slug": "mcp-hf", "url": "https://huggingface.co/mcp", "categories": ["models"],
     "read_only": True, "enabled": True, "secret_env": "HF_TOKEN"},
    {"name": "Playwright (browser-service)", "slug": "mcp-playwright", "url": "http://browser-service:3000/mcp",
     "categories": ["browser"], "read_only": True, "enabled": True, "secret_env": None},
    {"name": "X MCP", "slug": "mcp-x", "url": "https://api.x.com/mcp", "categories": ["social"], "read_only": True,
     "enabled": False, "secret_env": "X_BEARER_TOKEN"},
]


def seed(db) -> int:
    n = 0
    for s in SEEDS:
        if db.execute(select(Connection).where(Connection.slug == s["slug"])).scalar_one_or_none():
            continue
        db.add(Connection(connection_id=new_id("conn"), connector_type="mcp", category="mcp", name=s["name"],
                          slug=s["slug"], config={"url": s["url"], "transport": "streamable_http"}, secrets={},
                          is_enabled=s["enabled"], tags=["mcp", *s["categories"]],
                          meta={"categories": s["categories"], "read_only": s["read_only"], "secret_env": s["secret_env"]}))
        n += 1
    db.flush()
    return n


def servers(*, enabled_only: bool = True) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        q = select(Connection).where(Connection.category == "mcp")
        if enabled_only:
            q = q.where(Connection.is_enabled.is_(True))
        return [{"id": c.connection_id, "name": c.name, "url": (c.config or {}).get("url"),
                 "transport": (c.config or {}).get("transport", "streamable_http"),
                 "categories": (c.meta or {}).get("categories", []), "read_only": (c.meta or {}).get("read_only", True),
                 "secret_env": (c.meta or {}).get("secret_env")} for c in db.execute(q).scalars() if not (c.meta or {}).get("management_archived")]


def available_categories() -> list[str]:
    return sorted({cat for s in servers() for cat in s["categories"]})


def _default_client(cfg: dict[str, dict[str, Any]]):
    from langchain_mcp_adapters.client import MultiServerMCPClient

    return MultiServerMCPClient(cfg)


# Offline-mockable transport: tests swap the factory for one returning a fake client with ``get_tools()``.
CLIENT_FACTORY: dict[str, Callable[[dict[str, dict[str, Any]]], Any]] = {"make": _default_client}


def ensure_seeded() -> int:
    """Seed the registry once (idempotent); called lazily by discovery so a fresh DB has the defaults."""
    with SessionLocal() as db:
        n = seed(db)
        db.commit()
    return n


def client_config(category: str | None, *, server_id: str | None = None, include_disabled: bool = False,
                  read_only_only: bool = False) -> dict[str, dict[str, Any]]:
    """Build private transport settings only for the servers requested by discovery or execution."""
    import os
    from infra.connectors.secrets import decrypt_all
    cfg = {}
    with SessionLocal() as db:
        query = select(Connection).where(Connection.category == "mcp")
        if server_id:
            query = query.where(Connection.connection_id == server_id)
        if not include_disabled:
            query = query.where(Connection.is_enabled.is_(True))
        for connection in db.scalars(query):
            meta, config = connection.meta or {}, connection.config or {}
            if meta.get("management_archived") or (category is not None and category not in meta.get("categories", [])):
                continue
            if read_only_only and not meta.get("read_only", True):
                continue
            if config.get("transport", "streamable_http") not in ("streamable_http", "sse", "http"):
                continue
            stored = decrypt_all(connection.secrets or {})
            headers = {}
            fallback = os.getenv(meta.get("secret_env") or "")
            if fallback: headers["Authorization"] = f"Bearer {fallback}"
            if stored.get("token"): headers["Authorization"] = f"Bearer {stored['token']}"
            headers.update(stored.get("headers") or {})
            key = connection.name if connection.name not in cfg else connection.connection_id
            cfg[key] = {"url": config.get("url"), "transport": config.get("transport", "streamable_http"), "headers": headers}
    return cfg


async def _tools(category: str, *, read_only_only: bool = False) -> list[Any]:
    cfg = client_config(category, read_only_only=read_only_only)
    if not cfg:
        return []
    return list(await CLIENT_FACTORY["make"](cfg).get_tools())


async def server_tools(identifier: str) -> list[dict[str, Any]]:
    cfg = client_config(None, server_id=identifier, include_disabled=True)
    if not cfg:
        return []
    tools = await CLIENT_FACTORY["make"](cfg).get_tools()
    return [{"name": tool.name, "description": (tool.description or "")[:1000]} for tool in tools]


async def available_tools(category: str) -> list[dict[str, Any]]:
    """List tools of the servers in one category (progressive discovery)."""
    return [{"name": t.name, "description": (t.description or "")[:200]} for t in await _tools(category)]


async def call_tool(category: str, name: str, args: dict[str, Any]) -> Any:
    """Call one tool of a read-only server in ``category``."""
    if not any(category in s["categories"] and s["read_only"] for s in servers()):
        raise LookupError(f"no enabled read-only MCP server in category {category}")
    for t in await _tools(category, read_only_only=True):
        if t.name == name:
            return await t.ainvoke(args)
    raise LookupError(f"MCP tool {name} not found in category {category}")
