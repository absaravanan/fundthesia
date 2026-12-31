"""Register and knowledge-graph writes (append-only, bitemporal) and as-of reads.

* Every write appends a ``register_changelog`` row (seq-ordered) with evidence and rationale.
* Corrections close the old row (``superseded_at``) and add a new one; nothing is deleted.
* ``register_as_of(d)`` returns facts valid on d **and** recorded on or before d, so a move learned in
  week 10 and backdated to week 2 is invisible in a week-2 replay.
* Merge = redirect (``kg_nodes.redirect_to``); splits are manual.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from db.kg_models import (
    NODE_KINDS,
    STATUSES,
    Affiliation,
    Channel,
    Edge,
    Identity,
    Node,
    RegisterChangelog,
    RegisterMembership,
)
from db.types import new_id, now

_LOCK = 74_2026_16


class RegisterError(ValueError):
    pass


# ---------------------------------------------------------------------------
# Changelog
# ---------------------------------------------------------------------------


def log(db: Session, *, action: str, args: dict[str, Any], actor: str, evidence: list | None = None,
        rationale: str | None = None, model: str | None = None, prompt_ref: str | None = None,
        outcome: str = "applied", reject_reason: str | None = None, valid_from: datetime | None = None,
        recorded_at: datetime | None = None) -> RegisterChangelog:
    db.execute(text("select pg_advisory_xact_lock(:k)"), {"k": _LOCK})
    last = db.execute(select(RegisterChangelog.seq).order_by(RegisterChangelog.seq.desc()).limit(1)).scalar()
    row = RegisterChangelog(id=new_id("rcl"), seq=(last or 0) + 1, action=action, args=_jsonable(args),
                            evidence=evidence or [], rationale=rationale, actor=actor, model=model,
                            prompt_ref=prompt_ref, outcome=outcome, reject_reason=reject_reason,
                            valid_from=valid_from, recorded_at=recorded_at or now())
    db.add(row)
    db.flush()
    return row


def _jsonable(v: Any) -> Any:
    import json

    return json.loads(json.dumps(v, default=str))


# ---------------------------------------------------------------------------
# Nodes and status
# ---------------------------------------------------------------------------


def resolve_id(db: Session, node_id: str) -> str:
    seen = set()
    cur = node_id
    while cur and cur not in seen:
        seen.add(cur)
        n = db.get(Node, cur)
        if n is None or not n.redirect_to:
            return cur
        cur = n.redirect_to
    return cur


def get_node(db: Session, node_id: str) -> Node | None:
    return db.get(Node, resolve_id(db, node_id))


def upsert_node(db: Session, *, id: str, kind: str, name: str, attrs: dict | None = None, pack: str = "frontier",
                tier: int | None = None, status: str | None = None, actor: str = "seed", rationale: str | None = None,
                evidence: list | None = None, valid_from: datetime | None = None,
                recorded_at: datetime | None = None, snapshot_metadata: bool = True) -> Node:
    if kind not in NODE_KINDS:
        from db.workspace_models import Workspace
        from infra.workspace import workspace_id
        from services.workspaces import active_config
        workspace = db.get(Workspace, workspace_id())
        from services.workspaces.entity_types import effective
        configured = {entity.get("node_kind") or entity["id"] for entity in effective(db, active_config(db, workspace).body)} if workspace else set()
        if kind not in configured:
            raise RegisterError(f"node kind {kind!r} is not configured for this workspace")
    n = db.get(Node, id)
    created = n is None
    previous_name = n.name if n is not None else None
    if created:
        n = Node(id=id, kind=kind, name=name, pack=pack, tier=tier, attrs=attrs or {}, created_at=recorded_at or now())
        db.add(n)
    else:
        n.name, n.tier = name, tier if tier is not None else n.tier
        n.attrs = {**(n.attrs or {}), **(attrs or {})}
    db.flush()
    if not created and previous_name != name and snapshot_metadata:
        from services.workspaces.entities import record_snapshot, snapshots
        previous = snapshots(db, [n.id]).get(n.id)
        if previous:
            record_snapshot(db, n, name=name, fields=previous.value["fields"], actor=actor, at=recorded_at)
    if created:
        log(db, action="add_entity", args={"id": id, "kind": kind, "name": name, "attrs": attrs or {}}, actor=actor,
            evidence=evidence, rationale=rationale, valid_from=valid_from, recorded_at=recorded_at)
    if status:
        set_status(db, id, status, actor=actor, rationale=rationale, valid_from=valid_from, recorded_at=recorded_at,
                   _log=not created or status != "watch")
    return n


def current_status(db: Session, node_id: str, as_of: datetime | None = None) -> str | None:
    q = _bitemporal(select(RegisterMembership).where(RegisterMembership.node_id == node_id), RegisterMembership, as_of)
    row = db.execute(q.order_by(RegisterMembership.recorded_at.desc()).limit(1)).scalars().first()
    return row.status if row else None


def set_status(db: Session, node_id: str, status: str, *, actor: str, rationale: str | None = None,
               valid_from: datetime | None = None, recorded_at: datetime | None = None, _log: bool = True) -> None:
    if status not in STATUSES:
        raise RegisterError(f"status {status!r}")
    t = recorded_at or now()
    for row in db.execute(select(RegisterMembership).where(RegisterMembership.node_id == node_id,
                                                           RegisterMembership.superseded_at.is_(None))).scalars():
        if row.status == status:
            return
        row.superseded_at = t
        row.valid_to = valid_from or t
    db.add(RegisterMembership(id=new_id("mem"), node_id=node_id, status=status, rationale=rationale,
                              valid_from=valid_from or t, recorded_at=t))
    db.flush()
    if _log:
        log(db, action="set_status", args={"id": node_id, "status": status}, actor=actor, rationale=rationale,
            valid_from=valid_from, recorded_at=recorded_at)


def merge(db: Session, loser: str, winner: str, *, actor: str, evidence: list | None = None,
          rationale: str | None = None) -> None:
    a, b = resolve_id(db, loser), resolve_id(db, winner)
    if a == b:
        return
    na = db.get(Node, a)
    na.redirect_to = b
    set_status(db, a, "retired", actor=actor, rationale=f"merged into {b}", _log=False)
    db.flush()
    log(db, action="merge", args={"loser": a, "winner": b}, actor=actor, evidence=evidence, rationale=rationale)


# ---------------------------------------------------------------------------
# Edges, affiliations, identities, channels
# ---------------------------------------------------------------------------


def add_edge(db: Session, *, src: str, dst: str, kind: str, attrs: dict | None = None, source_ev: str | None = None,
             valid_from: datetime | None = None, actor: str = "seed", recorded_at: datetime | None = None,
             replace: bool = True) -> Edge:
    src, dst = resolve_id(db, src), resolve_id(db, dst)
    t = recorded_at or now()
    if replace:
        for e in db.execute(select(Edge).where(Edge.src == src, Edge.dst == dst, Edge.kind == kind,
                                               Edge.superseded_at.is_(None))).scalars():
            if (e.attrs or {}) == (attrs or {}):
                return e
            e.superseded_at = t
    e = Edge(id=new_id("edge"), src=src, dst=dst, kind=kind, attrs=attrs or {}, source_ev=source_ev,
             valid_from=valid_from, recorded_at=t)
    db.add(e)
    db.flush()
    return e


def record_affiliation(db: Session, *, person: str, org: str, role: str | None = None,
                       valid_from: datetime | None = None, valid_to: datetime | None = None, source: str | None = None,
                       confidence: int = 80, actor: str = "seed", evidence: list | None = None,
                       recorded_at: datetime | None = None) -> Affiliation:
    t = recorded_at or now()
    if valid_from and valid_from > t:
        raise RegisterError("affiliation valid_from is in the future")
    person, org = resolve_id(db, person), resolve_id(db, org)
    for a in db.execute(select(Affiliation).where(Affiliation.person_id == person, Affiliation.org_id == org,
                                                  Affiliation.superseded_at.is_(None))).scalars():
        if a.role == role and a.valid_from == valid_from and a.valid_to == valid_to:
            return a
        a.superseded_at = t
    row = Affiliation(id=new_id("aff"), person_id=person, org_id=org, role=role, source=source, confidence=confidence,
                      valid_from=valid_from, valid_to=valid_to, recorded_at=t)
    db.add(row)
    db.flush()
    log(db, action="record_affiliation", args={"person": person, "org": org, "role": role,
                                               "valid_from": valid_from, "valid_to": valid_to},
        actor=actor, evidence=evidence, valid_from=valid_from, recorded_at=recorded_at)
    return row


def end_affiliation(db: Session, *, person: str, org: str, valid_to: datetime, actor: str,
                    evidence: list | None = None, recorded_at: datetime | None = None) -> None:
    cur = db.execute(select(Affiliation).where(Affiliation.person_id == resolve_id(db, person),
                                               Affiliation.org_id == resolve_id(db, org),
                                               Affiliation.superseded_at.is_(None))).scalars().first()
    if cur is None:
        raise RegisterError("no open affiliation to end")
    record_affiliation(db, person=person, org=org, role=cur.role, valid_from=cur.valid_from, valid_to=valid_to,
                       source=cur.source, confidence=cur.confidence, actor=actor, evidence=evidence,
                       recorded_at=recorded_at)


def link_identity(db: Session, *, node: str, platform: str, handle: str, numeric_id: str | None = None,
                  anchor: str = "declared", confidence: int = 90, evidence: list | None = None, actor: str = "seed",
                  recorded_at: datetime | None = None) -> Identity:
    node = resolve_id(db, node)
    handle = handle.strip().lstrip("@")
    q = select(Identity).where(Identity.platform == platform, Identity.superseded_at.is_(None))
    q = q.where(or_(Identity.numeric_id == numeric_id, Identity.handle.ilike(handle))) if numeric_id else \
        q.where(Identity.handle.ilike(handle))
    for ex in db.execute(q).scalars():
        if ex.node_id == node:
            if numeric_id and ex.numeric_id != numeric_id or ex.handle != handle:
                ex.superseded_at = recorded_at or now()  # rename: keep numeric id, new handle row
                break
            return ex
        raise RegisterError(f"{platform}:{handle} already belongs to {ex.node_id}")
    row = Identity(id=new_id("idn"), node_id=node, platform=platform, handle=handle, numeric_id=numeric_id,
                   anchor=anchor, confidence=confidence, evidence=evidence or [], recorded_at=recorded_at or now())
    db.add(row)
    db.flush()
    log(db, action="link_identity", args={"node": node, "platform": platform, "handle": handle,
                                          "numeric_id": numeric_id, "anchor": anchor},
        actor=actor, evidence=evidence, recorded_at=recorded_at)
    return row


def add_channel(db: Session, *, node: str, type: str, connector_type: str, config: dict, cadence: str | None = None,
                reliability: str = "A", actor: str = "seed", pack_source: str | None = None,
                evidence: list | None = None, rationale: str | None = None) -> Channel:
    node = resolve_id(db, node)
    ch = db.execute(select(Channel).where(Channel.node_id == node, Channel.type == type,
                                          Channel.connector_type == connector_type)).scalars().first()
    if ch is None:
        ch = Channel(id=new_id("chn"), node_id=node, type=type, connector_type=connector_type, config=config,
                     cadence=cadence, reliability=reliability, pack_source=pack_source)
        db.add(ch)
        db.flush()
        log(db, action="add_channel", args={"node": node, "type": type, "connector_type": connector_type,
                                            "config": config, "cadence": cadence},
            actor=actor, evidence=evidence, rationale=rationale)
    else:
        ch.config, ch.cadence, ch.reliability = config, cadence or ch.cadence, reliability
        if ch.status == "retired":
            ch.status = "active"
    db.flush()
    return ch


# ---------------------------------------------------------------------------
# As-of reads
# ---------------------------------------------------------------------------


def _bitemporal(q, model, as_of: datetime | None):
    if as_of is None:
        return q.where(model.superseded_at.is_(None))
    return q.where(
        model.recorded_at <= as_of,
        or_(model.superseded_at.is_(None), model.superseded_at > as_of),
        or_(model.valid_from.is_(None), model.valid_from <= as_of),
        or_(model.valid_to.is_(None), model.valid_to > as_of),
    )


def register_as_of(db: Session, as_of: datetime | None = None, *, kinds: Iterable[str] | None = None,
                   statuses: Iterable[str] = ("core", "watch")) -> list[dict[str, Any]]:
    q = _bitemporal(select(RegisterMembership, Node).join(Node, Node.id == RegisterMembership.node_id),
                    RegisterMembership, as_of).where(RegisterMembership.status.in_(tuple(statuses)))
    if as_of is not None:
        q = q.where(Node.created_at <= as_of)
    if kinds:
        q = q.where(Node.kind.in_(tuple(kinds)))
    out = {}
    for m, n in db.execute(q.order_by(RegisterMembership.recorded_at)):
        out[n.id] = {"id": n.id, "kind": n.kind, "name": n.name, "status": m.status, "tier": n.tier, "attrs": n.attrs}
    from services.workspaces.entities import enrich_register
    return enrich_register(db, list(out.values()), as_of)


def affiliations_as_of(db: Session, person: str, as_of: datetime | None = None) -> list[Affiliation]:
    q = _bitemporal(select(Affiliation).where(Affiliation.person_id == resolve_id(db, person)), Affiliation, as_of)
    return list(db.execute(q).scalars())


def members_as_of(db: Session, org: str, as_of: datetime | None = None) -> list[Affiliation]:
    q = _bitemporal(select(Affiliation).where(Affiliation.org_id == resolve_id(db, org)), Affiliation, as_of)
    return list(db.execute(q).scalars())


def identities_as_of(db: Session, node: str, as_of: datetime | None = None) -> list[Identity]:
    q = _bitemporal(select(Identity).where(Identity.node_id == resolve_id(db, node)), Identity, as_of)
    return list(db.execute(q).scalars())


def edges_as_of(db: Session, *, kind: str | None = None, src: str | None = None, dst: str | None = None,
                as_of: datetime | None = None) -> list[Edge]:
    q = select(Edge)
    if kind:
        q = q.where(Edge.kind == kind)
    if src:
        q = q.where(Edge.src == resolve_id(db, src))
    if dst:
        q = q.where(Edge.dst == resolve_id(db, dst))
    if as_of is None:
        current = now()
        q = q.where(or_(Edge.valid_from.is_(None), Edge.valid_from <= current),
                    or_(Edge.valid_to.is_(None), Edge.valid_to > current))
    return list(db.execute(_bitemporal(q, Edge, as_of)).scalars())


def find_by_name(db: Session, name: str, kinds: Iterable[str] | None = None) -> list[Node]:
    from sqlalchemy import func

    q = select(Node).where(Node.redirect_to.is_(None),
                           or_(func.lower(Node.name) == name.lower(),
                               Node.attrs["aliases"].astext.ilike(f'%"{name}"%')))
    if kinds:
        q = q.where(Node.kind.in_(tuple(kinds)))
    return list(db.execute(q).scalars())


def find_by_identity(db: Session, platform: str, handle: str | None = None, numeric_id: str | None = None
                     ) -> Node | None:
    q = select(Identity).where(Identity.platform == platform, Identity.superseded_at.is_(None))
    if numeric_id:
        q = q.where(Identity.numeric_id == numeric_id)
    elif handle:
        q = q.where(Identity.handle.ilike(handle.lstrip("@")))
    else:
        return None
    row = db.execute(q).scalars().first()
    return get_node(db, row.node_id) if row else None


def counts(db: Session) -> dict[str, int]:
    from sqlalchemy import func

    rows = db.execute(select(Node.kind, func.count()).where(Node.redirect_to.is_(None)).group_by(Node.kind))
    return {k: n for k, n in rows}


# ---------------------------------------------------------------------------
# Revert and unmerge (append-only: nothing is deleted, rows are closed or copied back)
# ---------------------------------------------------------------------------

REVERTIBLE = ("add_entity", "set_status", "merge", "record_affiliation", "link_identity", "add_channel", "judge",
              "split")
_NON_DEPENDENT = ("revert", "lock_claim", "competing_claim", "seed", "candidate_promoted", "candidate_rejected")


def _touches(row: RegisterChangelog) -> set[str]:
    """Register facts a changelog row writes; a later row touching one of them depends on it."""
    a = row.args or {}
    act = row.action
    if act == "add_entity":
        return {f"node:{a.get('id')}", f"status:{a.get('id')}"}
    if act == "set_status":
        return {f"status:{a.get('id')}"}
    if act in ("merge", "split"):
        return {f"status:{a.get('loser')}", f"redirect:{a.get('loser')}", f"node:{a.get('loser')}"}
    if act == "record_affiliation":
        return {f"aff:{a.get('person')}:{a.get('org')}"}
    if act == "link_identity":
        return {f"idn:{a.get('node')}:{a.get('platform')}"}
    if act == "add_channel":
        return {f"chn:{a.get('node')}:{a.get('type')}:{a.get('connector_type')}"}
    if act == "judge":
        return {f"jdg:{a.get('a')}:{a.get('b')}"}
    return set()


def dependents(db: Session, seq: int) -> list[RegisterChangelog]:
    """Later applied changes that build on changelog row ``seq`` (a revert must not pull the rug)."""
    target = db.execute(select(RegisterChangelog).where(RegisterChangelog.seq == seq)).scalar_one_or_none()
    if target is None:
        raise RegisterError(f"no changelog row seq={seq}")
    keys = _touches(target)
    created_node = (target.args or {}).get("id") if target.action == "add_entity" else None
    out = []
    for row in db.execute(select(RegisterChangelog).where(RegisterChangelog.seq > seq,
                                                          RegisterChangelog.outcome == "applied")
                          .order_by(RegisterChangelog.seq)).scalars():
        if row.action in _NON_DEPENDENT:
            continue
        if keys & _touches(row):
            out.append(row)
        elif created_node and created_node in _json_text(row.args):
            out.append(row)
    return out


def _json_text(v: Any) -> str:
    import json

    return json.dumps(v, default=str)


def _previous_status(db: Session, node_id: str, before: datetime) -> str | None:
    rows = db.execute(select(RegisterMembership).where(RegisterMembership.node_id == node_id,
                                                       RegisterMembership.recorded_at < before)
                      .order_by(RegisterMembership.recorded_at.desc())).scalars().all()
    return rows[0].status if rows else None


def _force_status(db: Session, node_id: str, status: str, t: datetime, rationale: str) -> None:
    for row in db.execute(select(RegisterMembership).where(RegisterMembership.node_id == node_id,
                                                           RegisterMembership.superseded_at.is_(None))).scalars():
        row.superseded_at = t
        row.valid_to = row.valid_to or t
    db.add(RegisterMembership(id=new_id("mem"), node_id=node_id, status=status, rationale=rationale,
                              valid_from=t, recorded_at=t))
    db.flush()


def _close_and_restore(db: Session, model, current, t: datetime, copy_fields: tuple[str, ...],
                       prefix: str) -> Any:
    """Close ``current``; re-add (as a new row) the row it superseded, if any. Returns the restored row."""
    from datetime import timedelta

    prev = None
    if current is not None:
        current.superseded_at = t
        lo, hi = current.recorded_at - timedelta(seconds=5), current.recorded_at + timedelta(seconds=5)
        prev = db.execute(select(model).where(model.superseded_at.between(lo, hi), model.id != current.id,
                                              *[getattr(model, f) == getattr(current, f) for f in copy_fields])
                          .order_by(model.recorded_at.desc())).scalars().first()
    restored = None
    if prev is not None:
        cols = {c.key: getattr(prev, c.key) for c in model.__table__.columns if c.key not in
                ("id", "recorded_at", "superseded_at")}
        restored = model(id=new_id(prefix), recorded_at=t, **cols)
        db.add(restored)
    db.flush()
    return restored


def unmerge(db: Session, loser: str, *, actor: str, reason: str, t: datetime | None = None) -> dict[str, Any]:
    """Undo a merge redirect: the loser is its own entity again with the status it had before the merge."""
    t = t or now()
    n = db.get(Node, loser)
    if n is None or not n.redirect_to:
        raise RegisterError(f"{loser} is not merged")
    winner = n.redirect_to
    n.redirect_to = None
    merged_at = db.execute(select(RegisterMembership.recorded_at).where(
        RegisterMembership.node_id == loser, RegisterMembership.status == "retired")
        .order_by(RegisterMembership.recorded_at.desc())).scalars().first() or t
    prev = _previous_status(db, loser, merged_at) or "watch"
    _force_status(db, loser, prev, t, f"unmerged from {winner}: {reason}")
    return {"loser": loser, "winner": winner, "status": prev}


def revert_change(db: Session, seq: int, *, actor: str, reason: str) -> dict[str, Any]:
    """Undo changelog row ``seq`` bitemporally and lock the affected field so it is not silently redone.

    * add_entity → entity retired; set_status → previous status restored; merge → redirect undone and the
      pair judged ``not_same``; record_affiliation / link_identity → the row closed and the row it replaced
      re-added; add_channel → channel retired; judge → verdict set back to ``unsure``.
    * Refused (``RegisterError``) when a later applied change depends on it, when it is already reverted,
      or for actions that cannot be reverted.
    * Writes a ``revert`` changelog row (``args.seq``) and marks the target ``reverted``.
    """
    from db.kg_models import ResolutionJudgement
    from services.kg import claims as claims_mod

    target = db.execute(select(RegisterChangelog).where(RegisterChangelog.seq == seq)).scalar_one_or_none()
    if target is None:
        raise RegisterError(f"no changelog row seq={seq}")
    if target.outcome == "reverted" or target.reverted_by:
        raise RegisterError(f"seq={seq} is already reverted")
    if target.outcome != "applied":
        raise RegisterError(f"seq={seq} was not applied ({target.outcome})")
    if target.action not in REVERTIBLE:
        raise RegisterError(f"action {target.action!r} cannot be reverted")
    deps = dependents(db, seq)
    if deps:
        raise RegisterError(f"seq={seq} has dependent later changes: " +
                            ", ".join(f"{d.seq}:{d.action}" for d in deps[:10]))
    a = dict(target.args or {})
    t = now()
    undone: dict[str, Any] = {"action": target.action}
    locks: list[tuple[str, str, Any]] = []  # (entity, prop, value)

    if target.action == "add_entity":
        _force_status(db, a["id"], "retired", t, f"revert of seq {seq}: {reason}")
        locks.append((a["id"], "status", "retired"))
    elif target.action == "set_status":
        made = db.execute(select(RegisterMembership).where(
            RegisterMembership.node_id == a["id"], RegisterMembership.status == a["status"],
            RegisterMembership.recorded_at <= target.recorded_at).order_by(RegisterMembership.recorded_at.desc())
        ).scalars().first()
        prev = _previous_status(db, a["id"], made.recorded_at if made else target.recorded_at) or "candidate"
        cur = current_status(db, a["id"])
        if cur != a["status"]:
            raise RegisterError(f"status of {a['id']} is {cur}, not {a['status']}; nothing to revert")
        _force_status(db, a["id"], prev, t, f"revert of seq {seq}: {reason}")
        undone["restored_status"] = prev
        locks.append((a["id"], "status", prev))
    elif target.action == "merge":
        undone.update(unmerge(db, a["loser"], actor=actor, reason=f"revert of seq {seq}: {reason}", t=t))
        x, y = sorted((a["loser"], a["winner"]))
        j = db.execute(select(ResolutionJudgement).where(ResolutionJudgement.a == x, ResolutionJudgement.b == y)
                       ).scalar_one_or_none()
        if j is None:
            db.add(ResolutionJudgement(id=new_id("jdg"), a=x, b=y, verdict="not_same", by=actor,
                                       evidence=[{"revert_of": seq, "reason": reason}]))
        else:
            j.verdict, j.by = "not_same", actor
            j.evidence = [*(j.evidence or []), {"revert_of": seq, "reason": reason}]
        locks.append((a["loser"], "merged_into", None))
    elif target.action == "split":
        n = db.get(Node, a["loser"])
        n.redirect_to = a["winner"]
        _force_status(db, a["loser"], "retired", t, f"revert of split seq {seq}: {reason}")
        locks.append((a["loser"], "merged_into", a["winner"]))
    elif target.action == "record_affiliation":
        cur = db.execute(select(Affiliation).where(Affiliation.person_id == a["person"], Affiliation.org_id == a["org"],
                                                   Affiliation.superseded_at.is_(None))).scalars().first()
        restored = _close_and_restore(db, Affiliation, cur, t, ("person_id", "org_id"), "aff")
        undone["restored"] = bool(restored)
        locks.append((a["person"], f"affiliation:{a['org']}",
                      {"role": restored.role, "valid_to": str(restored.valid_to) if restored.valid_to else None}
                      if restored else None))
    elif target.action == "link_identity":
        cur = db.execute(select(Identity).where(Identity.node_id == a["node"], Identity.platform == a["platform"],
                                                Identity.superseded_at.is_(None))).scalars().first()
        restored = _close_and_restore(db, Identity, cur, t, ("node_id", "platform"), "idn")
        undone["restored"] = bool(restored)
        locks.append((a["node"], f"identity:{a['platform']}", restored.handle if restored else None))
    elif target.action == "add_channel":
        ch = db.execute(select(Channel).where(Channel.node_id == a["node"], Channel.type == a["type"],
                                              Channel.connector_type == a["connector_type"])).scalars().first()
        if ch is not None:
            ch.status = "retired"
        locks.append((a["node"], f"channel:{a['type']}:{a['connector_type']}", "retired"))
    elif target.action == "judge":
        j = db.execute(select(ResolutionJudgement).where(ResolutionJudgement.a == a["a"],
                                                         ResolutionJudgement.b == a["b"])).scalar_one_or_none()
        if j is not None:
            j.verdict, j.by = "unsure", actor
        locks.append((a["a"], f"judgement:{a['b']}", "unsure"))
    db.flush()
    row = log(db, action="revert", args={"seq": seq, "reverted_action": target.action, "target": a, **undone},
              actor=actor, rationale=reason)
    target.outcome, target.reverted_by = "reverted", row.id
    locked = []
    for entity, prop, value in locks:
        if db.get(Node, entity) is None:
            continue
        c = claims_mod.lock(db, entity=entity, prop=prop, value=value, actor=actor,
                            rationale=f"revert of seq {seq}: {reason}")
        locked.append({"entity": entity, "prop": prop, "claim": c.id})
    db.flush()
    return {"reverted": seq, "revert_seq": row.seq, "action": target.action, "undone": undone, "locked": locked}
