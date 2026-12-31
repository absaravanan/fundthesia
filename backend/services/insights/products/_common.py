"""Shared helpers for the plane-6 signal products: point-in-time type_fields, deterministic signal insights,
pack files (stack profile, theme map) and alert events on the outbox. No LLM, no network, no ``now()`` in logic."""

from __future__ import annotations

import hashlib
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from db.insight_models import Extraction, Insight, Story

VISIBLE = ("verified", "caveated", "published")
PACK_DIR = Path(__file__).resolve().parents[3] / "packs" / "frontier"
SIGNAL_TOPIC = "signal_alert"  # outbox topic the pipeline routes (handler registered by the lead)


def type_fields(db: Session, insight: Insight) -> dict[str, Any]:
    """Reader type_fields for an insight: latest ok extraction of its story, else ``features.type_fields``."""
    ext = db.execute(select(Extraction).where(Extraction.story_id == insight.story_id, Extraction.status == "ok")
                     .order_by(Extraction.created_at.desc()).limit(1)).scalar_one_or_none()
    tf = ((ext.output or {}).get("type_fields") if ext else None) or {}
    return {**((insight.features or {}).get("type_fields") or {}), **tf}


def lab_of(insight: Insight) -> str | None:
    return next((e for e in insight.entities or [] if e.startswith("lab:")), None)


def basis_of(insight: Insight) -> str:
    return "reported" if (insight.features or {}).get("source_tier") in ("filing", "official", "lab") else "estimate"


def signal_id(*parts: Any) -> str:
    from infra.workspace import CURRENT_WORKFLOW_PRIVATE, current_scope
    scope = current_scope()
    if scope.workspace_id != "frontier" or CURRENT_WORKFLOW_PRIVATE.get():
        parts = (scope.workspace_id, scope.user_id if CURRENT_WORKFLOW_PRIVATE.get() else "workspace", *parts)
    return "ins_sig_" + hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


def put_evidence(db: Session, *, producer: str, value: Any, available_at: datetime, inputs: list[str] | None = None
                 ) -> str:
    from services.evidence import store as evidence

    return evidence.put(db, kind="tool_result", value=value, producer=producer, available_at=available_at,
                        inputs=[i for i in (inputs or []) if isinstance(i, str) and i.startswith("ev-")]).id


def emit_insight(db: Session, *, key: tuple, type: str, claim: str, entities: list[str], available_at: datetime,
                 evidence_ids: list[str], features: dict[str, Any], tier: str = "low", status: str = "draft",
                 themes: list[str] | None = None, exposure_paths: list[dict] | None = None,
                 thesis_impacts: list[dict] | None = None, data_limitations: list[str] | None = None,
                 confidence: float | None = None) -> tuple[Insight, bool]:
    """Idempotent signal insight (deterministic id from ``key``). Returns (insight, created)."""
    iid = signal_id(type, *key)
    row = db.get(Insight, iid)
    if row is not None:
        return row, False
    sid = "st_" + iid[len("ins_"):]
    if db.get(Story, sid) is None:
        db.add(Story(id=sid, title=claim[:300], entities=entities, first_seen_at=available_at,
                     last_seen_at=available_at, available_at=available_at, status="insight"))
    row = Insight(id=iid, story_id=sid, type=type, claim=claim, entities=entities, evidence_ids=evidence_ids,
                  citations=[{"text": claim, "ev": evidence_ids[:3], "status": "ok"}] if evidence_ids else [],
                  exposure_paths=exposure_paths or [], thesis_impacts=thesis_impacts or [], themes=themes or [],
                  features={"producer": "code", **features}, tier=tier, status=status, available_at=available_at,
                  data_limitations=data_limitations or [], confidence=confidence, change_kind="new",
                  tier_rationale="code signal (deterministic job)", audience_takes={})
    db.add(row)
    db.flush()
    return row, True


def emit_alert(db: Session, kind: str, payload: dict[str, Any], *, key: str) -> None:
    """Alert-worthy change record on the transactional outbox (topic ``signal_alert``); deduped by key."""
    from db.data_models import Outbox
    from infra import outbox
    from infra.workspace import CURRENT_WORKFLOW_PRIVATE

    if CURRENT_WORKFLOW_PRIVATE.get():
        return

    if db.execute(select(Outbox.id).where(Outbox.topic == SIGNAL_TOPIC, Outbox.key == key)).first():
        return
    outbox.emit(db, SIGNAL_TOPIC, {"kind": kind, **payload}, key=key)


@lru_cache(maxsize=4)
def _yaml(path: str) -> Any:
    p = Path(path)
    return yaml.safe_load(p.read_text()) if p.exists() else None


def _workspace_profile(key: str, legacy_path: str):
    from db.base import SessionLocal
    from db.workspace_models import Workspace
    from infra.workspace import workspace_id
    from services.config import store
    from services.workspaces.runtime import resolve
    with SessionLocal() as db:
        runtime = resolve(db, allow_archived=True)
        try:
            return store.ConfigView(db, runtime.default_pack).body("rules", key)["table"]
        except store.ConfigNotFound:
            workspace = db.get(Workspace, workspace_id())
            # Only the migrated workspace retains its original file-based
            # profiles. Enabling a module never imports another fund's defaults.
            if workspace.created_by == "migration" and runtime.default_pack == "frontier":
                return _yaml(str(PACK_DIR / legacy_path))
            return None


def stack_profile() -> dict[str, Any]:
    return _workspace_profile("stack_profile", "stack.yaml") or {"models": []}


def theme_map() -> dict[str, list[dict[str, Any]]]:
    return _workspace_profile("theme_map", "exposure/_themes.yaml") or {}
