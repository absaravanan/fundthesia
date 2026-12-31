"""HTTP API: ``/intel`` (product) and ``/system`` (harness owner). Routers register themselves here."""

from __future__ import annotations

import importlib
import logging

from fastapi import APIRouter

from api.investment_errors import ERROR_RESPONSES, applies

logger = logging.getLogger(__name__)

ROUTER_MODULES = [
    "api.workspaces",
    "api.workspace_catalog",
    "api.conversations",
    "api.chat_attachments",
    "api.publication",
    "api.session_auth",
    "api.console",
    "api.management",
    "api.usage",
    "api.knowledge",
    "api.notifications",
    "api.system.auth",
    "api.system.agents",
    "api.system.push",
    "api.system.runs",
    "api.system.config",
    "api.system.schedules",
    "api.system.tasks",
    "api.system.ops",
    "api.system.register",
    "api.system.quality",
    "api.system.operations",
    "api.intel.feed",
    "api.intel.experience",
    "api.intel.preferences",
    "api.intel.entities",
    "api.intel.insights",
    "api.intel.book",
    "api.intel.portfolio",
    "api.intel.investment_metrics",
    "api.intel.investment_reviews",
    "api.intel.investment_monitoring",
    "api.intel.investment_relevance",
    "api.intel.investment_reports",
    "api.intel.investment_valuation",
    "api.intel.investment_workflows",
    "api.intel.investment_scenarios",
    "api.intel.investment_risk",
    "api.intel.investment_performance",
    "api.system.research_evaluation",
    "api.system.forecast_evaluation",
    "api.system.workflow_measurement",
    "api.intel.radar",
    "api.intel.theses",
    "api.intel.entity_research",
    "api.intel.directory_compat",
    "api.intel.reports",
    "api.intel.ask",
    "api.intel.watch",
    "api.intel.signals",
]


def build_router() -> APIRouter:
    root = APIRouter()
    for name in ROUTER_MODULES:
        try:
            mod = importlib.import_module(name)
        except ModuleNotFoundError as exc:
            if exc.name == name:
                continue
            raise
        responses = ERROR_RESPONSES if applies("/api" + mod.router.prefix) else {}
        root.include_router(mod.router, responses=responses)
        if name not in {"api.workspaces", "api.workspace_catalog", "api.session_auth"}:
            root.include_router(mod.router, prefix="/workspaces/{workspace_id}", responses=responses)
    return root
