"""Test helpers: seed fake model profiles and small packs."""

from __future__ import annotations

from typing import Any

from services.config import store

FAKE_PROFILES = {
    "triage": {"model": "fake/cheap", "max_output_tokens": 500},
    "extract": {"model": "fake/strong", "max_output_tokens": 1500},
    "writer": {"model": "fake/strong", "max_output_tokens": 2000},
    "orchestrator": {"model": "fake/strong", "max_output_tokens": 2000, "max_tool_rounds": 8},
    "judge_a": {"model": "fake-judge/a", "max_output_tokens": 800},
    "cheap": {"model": "fake/cheapest", "max_output_tokens": 300},
}


def seed_profiles(db, profiles: dict[str, Any] | None = None) -> None:
    for name, body in (profiles or FAKE_PROFILES).items():
        store.propose(db, pack=store.GLOBAL_PACK, kind="model_profile", key=name, body=body, author="test",
                      status="active")
    db.commit()


def put(db, pack: str, kind: str, key: str, body: Any, status: str = "active"):
    row = store.propose(db, pack=pack, kind=kind, key=key, body=body, author="test", status=status)
    db.commit()
    return row


def prompt_body(id: str, version: int, system: str, user: str, role: str | None = None) -> dict:
    front = {"id": id, "version": version}
    if role:
        front["role"] = role
    return {"front": front, "text": f"# system\n{system}\n# user\n{user}\n"}
