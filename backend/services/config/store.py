"""Config store: versioned ``config_objects`` with a draft → shadow → active → retired lifecycle.

Steps never hard-code domain logic; they read prompts, insight types, rules,
presets and model profiles through a :class:`ConfigView`, which pins the
version of every object it hands out. The pins go into the run fingerprint, so
a replay constructed with the same pins reads exactly the same config.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import jsonschema
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from db.config_models import CONFIG_KINDS, ConfigObject, PackHead, PackRelease
from db.types import new_id, now, sha256
from infra.workspace import workspace_id
from services import audit
from services.config.schemas import schema_for

GLOBAL_PACK = "_global"


class ConfigError(ValueError):
    """Validation or lifecycle error; message is lint-style so agents can fix the file."""


class ConfigNotFound(KeyError):
    pass


def validate(kind: str, body: Any, *, pack: str | None = None, key: str | None = None,
             db: Session | None = None) -> None:
    if kind not in CONFIG_KINDS:
        raise ConfigError(f"unknown kind {kind!r}; expected one of {', '.join(CONFIG_KINDS)}")
    validator = jsonschema.Draft202012Validator(schema_for(kind))
    errors = sorted(validator.iter_errors(body), key=lambda e: list(e.path))
    if errors:
        lines = [f"{kind}: {'/'.join(str(p) for p in e.path) or '<root>'}: {e.message}" for e in errors[:10]]
        raise ConfigError("; ".join(lines))
    if kind == "rules" and key in {"monitor", "stack_profile", "theme_map"}:
        from services.workspaces.profiles import validate as validate_profile
        try:
            validate_profile(key, body["table"])
        except (ValueError, jsonschema.ValidationError) as exc:
            raise ConfigError("invalid workspace module profile") from exc
    _semantic_checks(kind, body)
    _judge_family_checks(kind, body, pack=pack, key=key, db=db)


def _semantic_checks(kind: str, body: dict[str, Any]) -> None:
    """Policy-level checks that JSON Schema cannot express (hard limits, v3 'what agents can never change')."""
    if kind == "agent":
        front = body["front"]
        if front["trust_tier"] == "reader" and (front.get("tools") or (front.get("max_tool_rounds") or 0) > 0):
            raise ConfigError("agent: a reader-tier agent cannot have tools (readers stay tool-less)")
    if kind == "block":
        impl = body["impl"]
        if body.get("infrastructure") and impl["kind"] != "deterministic":
            raise ConfigError("block: infrastructure blocks cannot be llm or agent")
        if impl["kind"] == "agent" and not impl.get("agent"):
            raise ConfigError("block: impl.agent is required when impl.kind is agent")
    if kind == "preset":
        ids = [s["id"] for s in body["steps"]]
        if len(set(ids)) != len(ids):
            raise ConfigError("preset: duplicate step ids")
        for s in body["steps"]:
            for dep in s.get("depends_on", []) + _as_list(s.get("input_from")):
                if dep not in ids:
                    raise ConfigError(f"preset: step {s['id']} depends on unknown step {dep}")


# ---------------------------------------------------------------------------
# Judge ≠ writer model family, at write/import time (not only at call time)
# ---------------------------------------------------------------------------

JUDGE_PROFILES = ("judge_a", "judge_b")  # T3 verifier, debate judge, grader, risk reviewer
WRITER_PROFILES = ("writer", "extract")  # what judges check: writers' drafts and readers' extractions


def _profile_model(db: Session | None, pack: str | None, profile: str, *, overrides: dict[str, Any] | None = None,
                   pending: tuple[str, dict[str, Any]] | None = None) -> str | None:
    """The model a profile resolves to for ``pack``: pack override → active ``_global`` profile → default; env wins.
    ``pending`` is the (profile, body) being written; ``overrides`` a pack's ``model_overrides`` being written."""
    import os

    from services.llm.roles import DEFAULT_PROFILES

    env = os.getenv(f"LLM_MODEL_{profile.upper()}")
    if env:
        return env
    if overrides is not None and (overrides.get(profile) or {}).get("model"):
        return overrides[profile]["model"]
    if overrides is None and db is not None and pack and pack != GLOBAL_PACK:
        try:
            ov = (get_active(db, pack, "pack", pack, fallback_global=False).body.get("model_overrides") or {})
            if (ov.get(profile) or {}).get("model"):
                return ov[profile]["model"]
        except ConfigNotFound:
            pass
    if pending is not None and pending[0] == profile:
        return pending[1].get("model")
    if db is not None:
        try:
            return get_active(db, GLOBAL_PACK, "model_profile", profile, fallback_global=False).body.get("model")
        except ConfigNotFound:
            pass
    return (DEFAULT_PROFILES.get(profile) or {}).get("model")


def _family_clash(judge_model: str | None, writer_model: str | None) -> bool:
    from services.llm.roles import same_family_forbidden

    return bool(judge_model and writer_model) and same_family_forbidden(judge_model, writer_model)


def _judge_family_checks(kind: str, body: Any, *, pack: str | None, key: str | None, db: Session | None) -> None:
    """A judge (T3 verifier / debate judge / grader) must resolve to another model family than the writer it checks.
    Checked for global ``model_profile`` rows, a pack's ``model_overrides``, and agent / block ``llm`` sections."""
    def pair_problems(overrides=None, pending=None) -> list[str]:
        out = []
        for j in JUDGE_PROFILES:
            jm = _profile_model(db, pack, j, overrides=overrides, pending=pending)
            for w in WRITER_PROFILES:
                wm = _profile_model(db, pack, w, overrides=overrides, pending=pending)
                if _family_clash(jm, wm):
                    out.append(f"{j} ({jm}) and {w} ({wm}) are the same model family")
        return out

    problems: list[str] = []
    if kind == "model_profile" and key in (*JUDGE_PROFILES, *WRITER_PROFILES):
        problems = pair_problems(pending=(key, body))
    elif kind == "pack" and body.get("model_overrides"):
        problems = pair_problems(overrides=body["model_overrides"])
    elif kind == "agent":
        front = body.get("front") or {}
        llm = front.get("llm") or {}
        role = llm.get("profile") or front.get("model_role") or "orchestrator"
        model = llm.get("model") or _profile_model(db, pack, role)
        if role in JUDGE_PROFILES or front.get("id") in ("grader", "debate_judge", "risk_reviewer"):
            for w in WRITER_PROFILES:
                wm = _profile_model(db, pack, w)
                if _family_clash(model, wm):
                    problems.append(f"judge agent {front.get('id')} ({model}) shares a model family with {w} ({wm})")
        elif role in WRITER_PROFILES and llm.get("model"):
            for j in JUDGE_PROFILES:
                jm = _profile_model(db, pack, j)
                if _family_clash(jm, model):
                    problems.append(f"writer agent {front.get('id')} ({model}) shares a model family with {j} ({jm})")
    elif kind == "block":
        llm = (body.get("impl") or {}).get("llm") or {}
        if llm.get("model") and llm.get("profile") in JUDGE_PROFILES:
            for w in WRITER_PROFILES:
                wm = _profile_model(db, pack, w)
                if _family_clash(llm["model"], wm):
                    problems.append(f"judge block {body.get('block')} ({llm['model']}) shares a family with {w} ({wm})")
    if problems:
        raise ConfigError(f"{kind}: judges must come from a different model family than the writer they check: "
                          + "; ".join(problems))


def _as_list(v: Any) -> list[str]:
    if v is None:
        return []
    return [v] if isinstance(v, str) else list(v)


def body_hash(body: Any) -> str:
    return sha256(body)


# ---------------------------------------------------------------------------
# Store operations
# ---------------------------------------------------------------------------


def latest_version(db: Session, pack: str, kind: str, key: str) -> int:
    v = db.execute(
        select(func.max(ConfigObject.version)).where(
            ConfigObject.pack == pack, ConfigObject.kind == kind, ConfigObject.key == key
        )
    ).scalar_one_or_none()
    return v or 0


def get_active(db: Session, pack: str, kind: str, key: str, *, fallback_global: bool = True) -> ConfigObject:
    row = db.execute(
        select(ConfigObject).where(
            ConfigObject.pack == pack, ConfigObject.kind == kind, ConfigObject.key == key,
            ConfigObject.status == "active",
        )
    ).scalar_one_or_none()
    if row is None and fallback_global and pack != GLOBAL_PACK:
        return get_active(db, GLOBAL_PACK, kind, key, fallback_global=False)
    if row is None:
        raise ConfigNotFound(f"{pack}/{kind}/{key}")
    return row


def get_version(db: Session, pack: str, kind: str, key: str, version: int) -> ConfigObject:
    row = db.execute(
        select(ConfigObject).where(
            ConfigObject.pack == pack, ConfigObject.kind == kind, ConfigObject.key == key,
            ConfigObject.version == version,
        )
    ).scalar_one_or_none()
    if row is None:
        raise ConfigNotFound(f"{pack}/{kind}/{key}@{version}")
    return row


def list_objects(db: Session, pack: str | None = None, kind: str | None = None,
                 status: str | None = "active") -> list[ConfigObject]:
    q = select(ConfigObject)
    if pack:
        q = q.where(ConfigObject.pack == pack)
    if kind:
        q = q.where(ConfigObject.kind == kind)
    if status:
        q = q.where(ConfigObject.status == status)
    return list(db.execute(q.order_by(ConfigObject.pack, ConfigObject.kind, ConfigObject.key)).scalars())


def propose(db: Session, *, pack: str, kind: str, key: str, body: Any, author: str = "system",
            change_note: str = "", status: str = "draft") -> ConfigObject:
    """Validate and save a new version (a draft by default). Never changes live config unless status='active'."""
    lock_pack(db, pack)
    validate(kind, body, pack=pack, key=key, db=db)
    try:
        parent = get_active(db, pack, kind, key, fallback_global=False).version
    except ConfigNotFound:
        parent = None
    row = ConfigObject(
        id=new_id("cfg"), pack=pack, kind=kind, key=key, version=latest_version(db, pack, kind, key) + 1,
        body=body, body_hash=body_hash(body), status="draft", parent_version=parent, author=author,
        change_note=change_note,
    )
    db.add(row)
    db.flush()
    audit.record(db, actor=author, action="config.propose", target=_ref(row), detail={"workspace_id": workspace_id(), "note": change_note})
    if status != "draft":
        set_status(db, row, status, actor=author)
    return row


def set_status(db: Session, row: ConfigObject, status: str, *, actor: str = "system",
               approved_by: str | None = None) -> ConfigObject:
    if row.workspace_id != workspace_id():
        raise ConfigNotFound("configuration not found")
    lock_pack(db, row.pack)
    allowed = {
        "draft": {"shadow", "active", "retired"},
        "shadow": {"active", "retired", "draft"},
        "active": {"retired"},
        "retired": {"active"},  # rollback
    }
    if status not in allowed.get(row.status, set()):
        raise ConfigError(f"cannot move {_ref(row)} from {row.status} to {status}")
    if status == "retired" and row.status == "active" and row.kind in {"pack", "agent"}:
        from services.workspaces.runtime import resolve
        runtime = resolve(db)
        if row.pack == runtime.default_pack and row.key == (runtime.default_pack if row.kind == "pack" else runtime.default_agent):
            raise ConfigError("change the shared workspace runtime before retiring its default pack or agent")
    if status == "retired" and row.status == "active" and row.kind in {"entity_type", "insight_type"}:
        from services.workspaces.references import retiring_catalog
        retiring_catalog(db, row)
    if status == "active":
        for other in db.execute(
            select(ConfigObject).where(
                ConfigObject.pack == row.pack, ConfigObject.kind == row.kind, ConfigObject.key == row.key,
                ConfigObject.status == "active", ConfigObject.id != row.id,
            )
        ).scalars():
            other.status = "retired"
            other.updated_at = now()
        row.approved_by = approved_by or row.approved_by
    old = row.status
    row.status = status
    row.updated_at = now()
    db.flush()
    audit.record(db, actor=actor, action=f"config.{status}", target=_ref(row),
                 detail={"workspace_id": workspace_id(), "from": old, "approved_by": approved_by})
    if status == "active" or old == "active":
        release(db, row.pack, actor=actor)
    return row


def rollback(db: Session, pack: str, kind: str, key: str, version: int, *, actor: str) -> ConfigObject:
    row = get_version(db, pack, kind, key, version)
    if row.status == "active":
        return row
    if row.status in ("draft", "shadow"):
        raise ConfigError("rollback targets a retired version; publish drafts instead")
    return set_status(db, row, "active", actor=actor, approved_by=actor)


def _ref(row: ConfigObject) -> str:
    return f"{row.pack}/{row.kind}/{row.key}@{row.version}"


# ---------------------------------------------------------------------------
# Per-run view with version pinning
# ---------------------------------------------------------------------------


@dataclass
class ConfigView:
    """Read config for one run. Records every version it serves; replays pass ``pins`` back in."""

    db: Session
    pack: str
    pins: dict[str, int] = field(default_factory=dict)
    frozen: bool = False  # True: only pinned versions may be read (replay)
    workspace_id: str = field(default_factory=workspace_id)

    def __post_init__(self):
        # One SELECT sees a single committed configuration snapshot. Pin the COMPLETE view,
        # so adding/retiring an object later cannot change list(), wildcard deps or fallbacks.
        if self.frozen:
            self.pins = dict(self.pins)
            return
        from infra.workspace import current_scope
        queued_pins = current_scope().config_pins
        if queued_pins is not None:
            prefixes = (f"{self.pack}/", f"{GLOBAL_PACK}/")
            pins = {k: v for k, v in queued_pins if k.startswith(prefixes)}
            pins.update(self.pins)
            self.pins, self.frozen = pins, True
            return
        snapshot = self.db.execute(select(ConfigObject).where(
            ConfigObject.pack.in_((self.pack, GLOBAL_PACK)), ConfigObject.status == "active",
        )).scalars().all()
        pins = {f"{r.pack}/{r.kind}/{r.key}": r.version for r in snapshot}
        pins.update(self.pins)
        self.pins = pins
        self.frozen = True

    @property
    def manifest_digest(self) -> str:
        return sha256(self.pins)

    def _get(self, pack: str, kind: str, key: str) -> ConfigObject:
        if self.workspace_id != workspace_id():
            raise ConfigNotFound("configuration view belongs to another workspace")
        ref = f"{pack}/{kind}/{key}"
        if ref not in self.pins:
            raise ConfigNotFound(f"{ref} is not in this run's release")
        row = get_version(self.db, pack, kind, key, self.pins[ref])
        if body_hash(row.body) != row.body_hash:
            raise ConfigError(f"immutable config body changed: {ref}")
        return row

    def get(self, kind: str, key: str) -> ConfigObject:
        try:
            return self._get(self.pack, kind, key)
        except ConfigNotFound:
            return self._get(GLOBAL_PACK, kind, key)

    def body(self, kind: str, key: str) -> Any:
        return self.get(kind, key).body

    def list(self, kind: str) -> list[ConfigObject]:
        prefix = f"{self.pack}/{kind}/"
        return [self._get(self.pack, kind, ref[len(prefix):]) for ref in sorted(self.pins)
                if ref.startswith(prefix)]

    def has(self, kind: str, key: str) -> bool:
        try:
            self.get(kind, key)
            return True
        except ConfigNotFound:
            return False


def lock_pack(db: Session, pack: str) -> None:
    # Stable across processes; no Python hash randomization, and no host mutex.
    key = int(sha256("config:" + workspace_id() + ":" + pack)[:15], 16)
    db.execute(text("select pg_advisory_xact_lock(:key)"), {"key": key})


def release(db: Session, pack: str, *, actor: str) -> PackRelease:
    lock_pack(db, pack)
    db.flush()
    rows = list_objects(db, pack)
    manifest = {f"{r.pack}/{r.kind}/{r.key}": {"version": r.version, "hash": r.body_hash} for r in rows}
    head = db.get(PackHead, {"pack": pack, "workspace_id": workspace_id()})
    if head is None:
        head = PackHead(pack=pack)
        db.add(head)
    row = PackRelease(id=new_id("release"), pack=pack, manifest_digest=sha256(manifest), manifest=manifest,
                      parent_id=head.release_id, actor=actor)
    db.add(row)
    # Persist the release before publishing its head; SQLAlchemy has no mapped
    # relationship to infer insert/update order from these explicit FK columns.
    db.flush()
    head.release_id = row.id
    db.flush()
    return row
