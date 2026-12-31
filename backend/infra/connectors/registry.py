"""Registry of connector types plus their YAML capability profiles."""

from __future__ import annotations

import importlib
import logging
from pathlib import Path
from typing import Any

import yaml

from infra.connectors.base import SourceConnector

logger = logging.getLogger(__name__)

_REGISTRY: dict[str, type[SourceConnector]] = {}
_LOADED = False
PROFILES_DIR = Path(__file__).parent / "profiles"

# Modules under infra.connectors.sources that define connector types.
BUILTIN_MODULES = (
    "rss",
    "crawl",
    "arxiv",
    "github",
    "edgar",
    "job_board",
    "page_diff",
    "huggingface",
    "x",
    "gdelt",
    "bluesky",
    "youtube",
    "scholar",
    "prices",
    "openalex",
    "crunchbase",
    "newsapi",
    "database",
    "site_map",
)


def register(cls: type[SourceConnector]) -> type[SourceConnector]:
    """Class decorator: ``@register`` on a SourceConnector subclass."""
    key = cls.spec.type
    if key in _REGISTRY and _REGISTRY[key] is not cls:
        raise ValueError(f"Connector type '{key}' registered twice")
    _REGISTRY[key] = cls
    return cls


def load_builtin_connectors() -> None:
    global _LOADED
    if _LOADED:
        return
    for mod in BUILTIN_MODULES:
        try:
            importlib.import_module(f"infra.connectors.sources.{mod}")
        except Exception as exc:  # keep the platform up if one connector breaks
            logger.error("Failed to load connector module %s: %s", mod, exc, exc_info=True)
    _LOADED = True


def get_connector_class(connector_type: str) -> type[SourceConnector]:
    load_builtin_connectors()
    try:
        return _REGISTRY[connector_type]
    except KeyError as exc:
        raise KeyError(f"Unknown connector type '{connector_type}'") from exc


def list_connector_types() -> list[dict[str, Any]]:
    load_builtin_connectors()
    out = []
    for key in sorted(_REGISTRY):
        cls = _REGISTRY[key]
        data = cls.spec.to_dict()
        data["profile"] = load_profile(key)
        out.append(data)
    return out


def load_profile(connector_type: str) -> dict[str, Any] | None:
    path = PROFILES_DIR / f"{connector_type}.yaml"
    if not path.exists():
        return None
    try:
        return yaml.safe_load(path.read_text()) or {}
    except yaml.YAMLError as exc:
        logger.warning("Bad capability profile %s: %s", path, exc)
        return None
