"""Private research → verified preview → optional review → shared workspace insight.

Callers own the transaction. Shared artifacts contain selected content and newly
published evidence; private chat/message identifiers stay on the private draft.
"""
import re
from datetime import datetime

from sqlalchemy import func, select

from db.chat_models import ChatMessage, Conversation
from db.data_models import Evidence
from db.insight_models import Insight, Story
from db.platform_models import SourceItem
from db.publication_models import InsightDraft, InsightPublisher
from db.types import new_id, now, sha256
from db.workspace_models import Workspace
from infra.workspace import current_scope
from services.evidence import store as evidence
from services.verify.quotes import normalise
from services.workspaces import active_config


class PublicationError(ValueError):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def config(db):
    workspace = db.get(Workspace, current_scope().workspace_id)
    if workspace is None or workspace.status != "active":
        raise PublicationError("workspace not found", 404)
    return workspace, active_config(db, workspace)


def content(row):
    return {"claim": row.claim, "summary": row.summary, "insight_type": row.insight_type,
            "entities": row.entities, "evidence_ids": row.evidence_ids,
            "supersedes_id": row.supersedes_id, "expected_insight_revision": row.expected_insight_revision}


def binding(row):
    return sha256({**content(row), "evidence_snapshot": row.evidence_snapshot, "config_revision": row.config_revision})


def workspace_entities(db):
    from db.kg_models import Node
    from services.config import store
    entities = {r.key: str(r.body.get("name") or r.key) for r in store.list_objects(db, kind="entity")}
    for node in db.scalars(select(Node).where(Node.redirect_to.is_(None))):
        entities.setdefault(node.id, node.name)
    return entities


def get_draft(db, draft_id, principal, *, owner=False, version=None):
    if owner and (principal.read_only or not principal.at_least("analyst")):
        raise PublicationError("requires insight publication permission", 403)
    row = db.get(InsightDraft, draft_id, with_for_update=True)
    if row is None or (owner and row.owner_id != principal.user_id):
        raise PublicationError("draft not found", 404)
    if version is not None and row.version != version:
        raise PublicationError("draft changed; reload before continuing", 409)
    return row


def create_draft(db, principal, *, claim, summary="", insight_type="research", entities=None,
                 evidence_ids=None, conversation_id=None, message_id=None,
                 supersedes_id=None, expected_insight_revision=None):
    if principal.read_only or not principal.at_least("analyst"):
        raise PublicationError("requires insight publication permission", 403)
    if conversation_id:
        chat = db.get(Conversation, conversation_id)
        if chat is None or chat.workspace_id != principal.workspace_id or chat.user_id != principal.user_id or chat.archived_at:
            raise PublicationError("conversation not found", 404)
        if message_id:
            message = db.get(ChatMessage, message_id)
            if message is None or message.conversation_id != chat.id or message.role != "assistant":
                raise PublicationError("assistant message not found", 404)
    elif message_id:
        raise PublicationError("conversation is required for a source message")
    if bool(supersedes_id) != (expected_insight_revision is not None):
        raise PublicationError("select both the prior insight and its expected revision")
    if supersedes_id and db.get(Insight, supersedes_id) is None:
        raise PublicationError("prior insight not found", 404)
    row = InsightDraft(id=new_id("draft"), owner_id=principal.user_id, visibility="private", claim=claim,
                       summary=summary, insight_type=insight_type, entities=list(entities or []),
                       evidence_ids=list(evidence_ids or []), origin_conversation_id=conversation_id,
                       origin_message_id=message_id, supersedes_id=supersedes_id,
                       expected_insight_revision=expected_insight_revision)
    db.add(row)
    db.flush()
    return row


def revise_draft(row, principal, *, claim, summary, insight_type, entities, evidence_ids,
                 supersedes_id=None, expected_insight_revision=None):
    if row.owner_id != principal.user_id:
        raise PublicationError("draft not found", 404)
    if row.status != "draft":
        raise PublicationError("withdraw a submitted draft before editing; published drafts are immutable", 409)
    row.claim, row.summary, row.insight_type = claim, summary, insight_type
    row.entities, row.evidence_ids = list(entities), list(evidence_ids)
    row.supersedes_id, row.expected_insight_revision = supersedes_id, expected_insight_revision
    row.verification, row.verified_payload_hash, row.evidence_snapshot = None, None, []
    row.allow_evidence_sharing = False
    row.version, row.updated_at = row.version + 1, now()
    return row


def snapshots(db, ids):
    if not ids or len(ids) != len(set(ids)):
        raise PublicationError("select one or more distinct evidence references")
    result = []
    at = now()
    for eid in ids:
        ev = db.get(Evidence, eid)
        if ev is None or ev.kind != "quote" or not isinstance(ev.value, str):
            raise PublicationError("selected evidence must be an accessible source quote")
        if ev.available_at is None or ev.available_at > at:
            raise PublicationError("evidence is not available yet")
        source = db.get(SourceItem, ev.source_item_id) if ev.source_item_id else None
        if source is None or (source.meta or {}).get("deleted") or not normalise(ev.value) or normalise(ev.value) not in normalise(source.text or ""):
            raise PublicationError("evidence needs an available matching source; missing or changed sources block publication")
        source_at = source.available_at or source.first_seen_at or source.fetched_at
        if source_at is None or source_at > at or source.fetched_at > at:
            raise PublicationError("supporting source is not available yet")
        # Copy only the selected quote and public source provenance, never tool
        # arguments, private metadata, source-chat IDs or surrounding messages.
        result.append({"value": ev.value, "source_item_id": source.item_id,
                       "source_digest": sha256(source.text or ""), "unit": ev.unit,
                       "source_title": source.title, "source_url": source.url,
                       "available_at": ev.available_at.isoformat(), "requires_sharing": ev.visibility == "private"})
    return result


def source_check(db, snapshot):
    for selected in snapshot:
        source = db.get(SourceItem, selected["source_item_id"], with_for_update=True)
        if source is None or (source.meta or {}).get("deleted") or sha256(source.text or "") != selected["source_digest"]:
            raise PublicationError("supporting source changed; verify the draft again", 409)
        if normalise(selected["value"]) not in normalise(source.text or ""):
            raise PublicationError("selected quote no longer matches its source", 409)


async def verify(db, row, principal):
    if row.owner_id != principal.user_id or row.status != "draft":
        raise PublicationError("only the creator can verify a private draft", 403)
    workspace, revision = config(db)
    from services.config import store
    types = {r.key for r in store.list_objects(db, kind="insight_type")}
    if row.insight_type not in (types or {"research"}):
        raise PublicationError("select a configured workspace insight type")
    entities = set(workspace_entities(db))
    if not set(row.entities) <= entities:
        raise PublicationError("entities must reference the workspace register")
    snapshot = snapshots(db, row.evidence_ids)
    quotes = [s["value"] for s in snapshot]
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", row.claim + "\n" + row.summary) if s.strip()]
    # Exact source-supported extracts need no model call. Interpretive prose
    # follows the existing judge contract and abstains when verification cannot run.
    unsupported = [s for s in sentences if not (len(normalise(s)) >= 12 and any(normalise(s) in normalise(q) for q in quotes))]
    exact = not unsupported
    checked = {"ok": exact, "method": "source_quotes" if exact else "judge", "issues": []}
    if len(sentences) > 50:
        checked = {"ok": False, "method": "judge", "issues": ["Limit the draft to 50 factual statements for verification."]}
    elif not exact:
        from services.llm.types import Abstain
        from services.verify.judge import judge
        judged = await judge(unsupported, quotes, writer_profile="writer",
                             ref={"workspace": workspace.id, "draft": row.id, "user": principal.user_id})
        unavailable = isinstance(judged, Abstain)
        checked = {"ok": not unavailable and not judged.issues, "method": "judge",
                   "issues": ["verification unavailable"] if unavailable else [i.model_dump() for i in judged.issues]}
    row.evidence_snapshot, row.verification, row.config_revision = snapshot, checked, revision.version
    row.verified_payload_hash = binding(row) if checked["ok"] else None
    row.version, row.updated_at = row.version + 1, now()
    db.flush()
    return row


def ready(db, row):
    workspace, revision = config(db)
    if not row.verification or not row.verification.get("ok") or row.verified_payload_hash != binding(row):
        raise PublicationError("verify the current draft before publishing", 409)
    if row.config_revision != revision.version:
        raise PublicationError("workspace settings changed; verify the draft again", 409)
    source_check(db, row.evidence_snapshot)
    return workspace, revision


def matching_insights(db, row):
    """Conservative exact-content matching, exclusively against shared heads.

    This offers reuse, not an inference that two differently worded findings
    mean the same thing. Private drafts, chats and personal runs are excluded.
    """
    if row.supersedes_id or not row.evidence_snapshot:
        return []
    from db.workflow_privacy import workflow_is_private
    support = {(quote["source_item_id"], normalise(quote["value"]), quote.get("unit")) for quote in row.evidence_snapshot}
    result = []
    candidates = db.scalars(select(Insight).where(Insight.status == "published", Insight.type == row.insight_type,
        func.lower(func.trim(Insight.claim)) == row.claim.strip().lower()).order_by(Insight.published_at.desc()))
    for insight in candidates:
        story = db.get(Story, insight.story_id)
        if workflow_is_private(db, insight.run_id) or (story is not None and workflow_is_private(db, story.run_id)):
            continue
        latest = db.scalar(select(Insight.id).where(Insight.story_id == insight.story_id).order_by(Insight.revision.desc()).limit(1))
        if latest != insight.id or set(insight.entities or []) != set(row.entities or []):
            continue
        summaries = {take.get("summary") for take in (insight.audience_takes or {}).values() if isinstance(take, dict)}
        if (row.summary or row.claim) not in summaries:
            continue
        quotes = [db.get(Evidence, identifier) for identifier in insight.evidence_ids]
        if not quotes or any(quote is None or quote.visibility != "workspace" or quote.kind != "quote" or not isinstance(quote.value, str) for quote in quotes):
            continue
        existing = {(quote.source_item_id, normalise(quote.value), quote.unit) for quote in quotes}
        if existing == support:
            result.append({"id": insight.id, "revision": insight.revision, "claim": insight.claim})
    return result


def submit(db, row, principal, *, share_selected_evidence=False):
    if row.owner_id != principal.user_id or row.status != "draft":
        raise PublicationError("only the creator can submit a private draft", 403)
    ready(db, row)
    if any(e["requires_sharing"] for e in row.evidence_snapshot) and not share_selected_evidence:
        raise PublicationError("confirm publishing the selected supporting quotes when submitting for review", 409)
    row.allow_evidence_sharing = share_selected_evidence
    row.status, row.version, row.updated_at = "submitted", row.version + 1, now()
    return row


def withdraw(row, principal):
    if row.owner_id != principal.user_id:
        raise PublicationError("draft not found", 404)
    if row.status != "submitted":
        raise PublicationError("only a submitted draft can be withdrawn", 409)
    row.status, row.version, row.updated_at = "draft", row.version + 1, now()
    row.allow_evidence_sharing = False
    return row


def _link_existing(db, row, principal, selected, request_id):
    insight = db.get(Insight, selected["id"])
    row.published_insight_id, row.publication_key, row.status = insight.id, request_id, "published"
    row.version, row.updated_at = row.version + 1, now()
    # A private link shares no new text/evidence, changes no attribution,
    # and emits no second workspace notification or publication ledger row.
    from services import audit
    audit.record(db, actor=principal.actor, action="insight.link_existing", target=insight.id, detail={"revision": insight.revision})
    db.flush()
    return insight


def publish(db, row, principal, *, request_id, share_selected_evidence=False, link_existing_insight_id=None, expected_shared_revision=None):
    if principal.read_only or not principal.at_least("analyst"):
        raise PublicationError("requires insight publication permission", 403)
    if row.published_insight_id:
        if row.publication_key != request_id:
            raise PublicationError("draft has already been published", 409)
        existing = db.get(Insight, row.published_insight_id)
        if existing is None:
            raise PublicationError("the published insight is no longer available", 410)
        return existing
    workspace = db.get(Workspace, principal.workspace_id, with_for_update=True)
    from services.auth import workspace_principal
    from services.auth.service import SERVICE_USER_ID, execution_principal, in_service_context
    if principal.user_id == SERVICE_USER_ID:
        if not in_service_context() or current_scope().workspace_id != workspace.id:
            raise PublicationError("workspace automation requires trusted context", 403)
        principal = execution_principal()
    else:
        principal = workspace_principal(db, principal, workspace.id)
    if principal.read_only or not principal.at_least("analyst"):
        raise PublicationError("requires insight publication permission", 403)
    workspace, revision = ready(db, row)
    if link_existing_insight_id and row.owner_id == principal.user_id:
        selected = next((match for match in matching_insights(db, row) if match["id"] == link_existing_insight_id and match["revision"] == expected_shared_revision), None)
        if selected is None:
            raise PublicationError("matching shared insight changed; reload its current revision", 409)
        return _link_existing(db, row, principal, selected, request_id)
    policy = revision.body["publication"]
    automatic_draft = row.owner_id == SERVICE_USER_ID
    needs_review = policy["review_required"] or (automatic_draft and (not policy["scheduled_publication"] or principal.user_id != SERVICE_USER_ID))
    if needs_review:
        if row.status != "submitted" or row.owner_id == principal.user_id or not principal.at_least("operator"):
            raise PublicationError("a different authorized reviewer must approve the submitted draft", 403)
        db.info.setdefault("review_publications", set()).add(row.id)
        row.reviewed_by = principal.user_id
    elif row.owner_id != principal.user_id:
        raise PublicationError("only the creator may publish this draft", 403)
    matches = matching_insights(db, row)
    if matches or link_existing_insight_id:
        automatic = principal.user_id == SERVICE_USER_ID and row.owner_id == SERVICE_USER_ID
        selected = next((match for match in matches if match["id"] == link_existing_insight_id and match["revision"] == expected_shared_revision), None)
        if automatic and not link_existing_insight_id and matches:
            selected = matches[0]
        if selected is None:
            raise PublicationError("a matching shared insight exists; review and link to its current revision", 409)
        return _link_existing(db, row, principal, selected, request_id)
    if any(e["requires_sharing"] for e in row.evidence_snapshot):
        consent = row.allow_evidence_sharing if row.owner_id != principal.user_id else share_selected_evidence
        if not consent:
            raise PublicationError("the creator must explicitly confirm sharing the selected supporting quotes", 409)
    duplicate = db.scalar(select(InsightDraft.id).where(InsightDraft.owner_id == row.owner_id, InsightDraft.publication_key == request_id, InsightDraft.id != row.id))
    if duplicate:
        raise PublicationError("publication request_id was already used", 409)
    shared = []
    for selected in row.evidence_snapshot:
        ev = evidence.put(db, kind="quote", value=selected["value"], source_item_id=selected["source_item_id"],
                          unit=selected["unit"], producer="publication:verified_quote", visibility="workspace",
                          available_at=datetime.fromisoformat(selected["available_at"]))
        shared.append(ev.id)
    previous = None
    if row.supersedes_id:
        previous = db.get(Insight, row.supersedes_id)
        if previous is None:
            raise PublicationError("prior insight not found", 404)
        story = db.get(Story, previous.story_id, with_for_update=True)
        if story is None:
            raise PublicationError("prior insight's story is unavailable", 409)
        latest = db.scalar(select(Insight).where(Insight.story_id == story.id).order_by(Insight.revision.desc()).limit(1))
        if latest.id != previous.id or latest.revision != row.expected_insight_revision or latest.status == "retracted":
            raise PublicationError("the shared insight changed; review its latest revision", 409)
    else:
        story = Story(id=new_id("sto"), namespace=f"live:{workspace.id}", pack="workspace", title=row.claim[:160],
                      available_at=now(), status="insight")
        db.info.setdefault("canonical_publications", set()).add(story.id)
        db.add(story)
        db.flush()
    insight = Insight(id=new_id("ins"), namespace=story.namespace, pack=story.pack, story_id=story.id,
                      revision=previous.revision + 1 if previous else 1,
                      supersedes_id=previous.id if previous else None, change_kind="correction" if previous else "new",
                      type=row.insight_type, claim=row.claim, entities=list(row.entities), evidence_ids=shared,
                      citations=[{"text": row.claim, "ev": shared, "status": "ok"}],
                      audience_takes={a["id"]: {"summary": row.summary or row.claim} for a in revision.body["audiences"]},
                      status="published", field_status={"claim": "publishable"}, tier="medium",
                      available_at=now(), published_at=now(), features={"verification": row.verification["method"]})
    db.info.setdefault("canonical_publications", set()).add(insight.id)
    db.add(insight)
    db.flush()
    db.add(InsightPublisher(insight_id=insight.id, user_id=row.owner_id, reviewed_by=row.reviewed_by,
                            config_revision=revision.version, origin_type="automation" if automatic_draft else "user"))
    row.published_insight_id, row.publication_key, row.status = insight.id, request_id, "published"
    row.version, row.updated_at = row.version + 1, now()
    from services.verify.ledger import append
    append(db, insight, "published")
    if previous:
        from services.insights.revise import record_correction
        record_correction(db, insight, "Verified correction published by a workspace member.",
                          detail={"trigger": "workspace_publication", "publisher": row.owner_id})
    from infra.outbox import emit
    emit(db, "insight_published", {"insight_id": insight.id, "revision": insight.revision}, key=insight.id)
    from services import audit
    audit.record(db, actor=principal.actor, action="insight.publish", target=insight.id,
                 detail={"workspace_id": workspace.id, "config_revision": revision.version,
                         "publisher": row.owner_id, "reviewed_by": row.reviewed_by})
    db.flush()
    return insight


def retract(db, insight_id, principal, *, expected_revision, reason):
    workspace = db.get(Workspace, principal.workspace_id, with_for_update=True)
    from services.auth import workspace_principal
    principal = workspace_principal(db, principal, workspace.id)
    if principal.read_only:
        raise PublicationError("read-only user", 403)
    current = db.get(Insight, insight_id)
    if current is None:
        raise PublicationError("insight not found", 404)
    author = db.get(InsightPublisher, current.id)
    if not principal.at_least("operator") and (author is None or author.user_id != principal.user_id):
        raise PublicationError("requires the publisher or a workspace operator", 403)
    story = db.get(Story, current.story_id, with_for_update=True)
    if story is None:
        raise PublicationError("story is unavailable", 409)
    latest = db.scalar(select(Insight).where(Insight.story_id == story.id).order_by(Insight.revision.desc()).limit(1))
    if latest.id != current.id or latest.revision != expected_revision or latest.status == "retracted":
        raise PublicationError("insight changed; review the latest revision", 409)
    from services.insights.revise import retract as retract_revision
    previous_status = current.status
    result = retract_revision(db, current.id, reason=reason, trigger="workspace_publication", as_of=now())
    # Preserve the old row for point-in-time reads. The new retraction head
    # controls current visibility; old revisions must not reappear in the feed.
    current.status = previous_status
    db.add(InsightPublisher(insight_id=result.id, user_id=principal.user_id,
                            config_revision=workspace.active_revision, origin_type="user"))
    from infra.outbox import emit
    emit(db, "insight_published", {"insight_id": result.id, "revision": result.revision}, key=result.id)
    db.flush()
    from services import audit
    audit.record(db, actor=principal.actor, action="insight.retract", target=result.id,
                 detail={"workspace_id": principal.workspace_id, "supersedes_id": current.id, "reason": reason})
    return result
