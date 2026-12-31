"""Every operation as an API route: POST /ops/{name} (same policy layer as agent tools and MCP)."""

from services.agents_v2.operations import as_router

router = as_router()
