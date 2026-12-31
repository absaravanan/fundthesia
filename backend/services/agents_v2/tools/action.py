"""``action`` (7): side effects. Operator tier only, behind HITL (``interrupt_on``) or a deterministic route rule.
``action_register_write`` carries the register agent's checks, caps and circuit breaker (ARCHITECTURE §4.1)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

from pydantic import Field, model_validator
from sqlalchemy import select

from db.base import SessionLocal
from db.insight_models import Alert, FollowUp, Insight
from db.kg_models import Node
from db.types import new_id
from services.agents_v2.tools.base import TRUST_OPERATOR, Req, ToolContext, ToolError, ToolResult, tool
from services.workflow.clock import parse_dt

A = dict(family="action", read_only=False, trust_tiers=TRUST_OPERATOR, provider="harness", evidence=False)
MAX_WRITES_PER_DAY = 100
CORE_CAP_PER_LAB, CORE_CAP_TOTAL = 12, 150


class PubReq(Req):
    draft_id: str


@tool("action_publish_insight", request=PubReq, description="Publish a verified insight (status → published, ledger "
      "row). Only verified/caveated insights; the publish gate already ran. Needs approval.", **A)
def action_publish_insight(ctx: ToolContext, req: PubReq):
    from services.verify.gate import require_publishable
    from services.verify.ledger import append

    with SessionLocal() as db:
        ins = db.get(Insight, req.draft_id)
        if ins is None or ins.status not in ("verified", "caveated"):
            raise ToolError("only verified or caveated insights can be published", code="invalid_state", retry="never")
        require_publishable(db, ins, as_of=ctx.as_of)
        ins.status, ins.published_at = "published", ctx.as_of
        append(db, ins, "published")
        db.commit()
    return ToolResult(data={"published": req.draft_id}, provenance=ctx.prov("insight store"))


class NotifyReq(Req):
    insight_id: str
    audience: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    channel: Literal["inbox", "email", "slack", "webhook"] = "inbox"


@tool("action_notify", request=NotifyReq, description="Send a published insight's code-rendered alert to an audience and "
      "channel, idempotently (alert_sends). Not for free-text messages.", **A)
def action_notify(ctx: ToolContext, req: NotifyReq):
    from infra.notifications import notify
    from services.delivery.outbox import enqueue
    from services.evidence import store as evidence
    from services.insights.products.alert import action_block, audience_presentation, render
    from services.verify.gate import require_publishable
    from services.workflow.ledgers import claim_alert

    with SessionLocal() as db:
        ins = db.get(Insight, req.insight_id)
        if ins is None or ins.status != "published":
            raise ToolError("insight is not published", code="invalid_state", retry="never")
        require_publishable(db, ins, as_of=ctx.as_of)
        namespace = f"replay:{ctx.pack}:{ctx.run_id}" if ctx.clock.is_replay else f"live:{ctx.pack}"
        if not claim_alert(db, story_id=ins.story_id, audience=req.audience, rule="manual", period=ctx.as_of.date().isoformat(),
                           insight_id=ins.id, channel=req.channel, namespace=namespace, revision=ins.revision):
            return ToolResult(data={"sent": False, "reason": "already sent today"}, provenance=ctx.prov("alert_sends"))
        presentation = audience_presentation(db, req.audience)
        title, body = render(ins, req.audience, evidence.get_many(db, ins.evidence_ids), presentation=presentation)
        a = Alert(namespace=namespace, id=new_id("alr"), insight_id=ins.id, story_id=ins.story_id, audience=req.audience, rule="manual",
                  title=title, body=body, action=action_block(ins, req.audience, presentation=presentation), status="sent", sent_at=ctx.as_of)
        db.add(a)
        if not ctx.clock.is_replay:
            notify(title, body, kind="alert", audience=req.audience, data={"insight_id": ins.id},
                   dedupe_key=f"manual:{namespace}:{ins.id}:{ins.revision}:{req.audience}", db=db)
        if req.channel != "inbox":
            enqueue(db, namespace=namespace, insight_id=ins.id, revision=ins.revision,
                    audience=req.audience, channel=req.channel, title=title, body=body,
                    data={"insight_id": ins.id}, alert_id=a.id)
        db.commit()
    return ToolResult(data={"sent": True, "alert_id": a.id}, provenance=ctx.prov("delivery"))


class WatchReq(Req):
    condition: str = Field(max_length=400, description="crux or condition text")
    entities: list[str] = Field(default_factory=list)
    types: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    due_at: str | None = None
    insight_id: str | None = None


@tool("action_create_watch", capability="watch", request=WatchReq, description="Create a watch condition (from a crux or falsifier) that new "
      "insights are matched against; opens a follow-up. Needs approval for operator agents.", hitl=False, **A)
def action_create_watch(ctx: ToolContext, req: WatchReq):
    with SessionLocal() as db:
        fu = FollowUp(id=new_id("fu"), insight_id=req.insight_id, kind="watch", text=req.condition,
                      entities=req.entities, rule={"entities": req.entities, "types": req.types, "keywords": req.keywords},
                      owner=ctx.principal.user_id, due_at=parse_dt(req.due_at) or ctx.as_of + timedelta(days=30))
        db.add(fu)
        db.commit()
    return ToolResult(data={"watch_id": fu.id}, provenance=ctx.prov("follow-ups"))


class DeepReq(Req):
    insight_id: str | None = None
    question: str | None = Field(default=None, max_length=600)


@tool("action_request_deep_dive", capability="reports", request=DeepReq, description="Start a deep-dive memo (orchestrator + ≤3 analysts + "
      "bull/bear + writer) as a background task; returns the task id. Costly: needs approval.", **A)
async def action_request_deep_dive(ctx: ToolContext, req: DeepReq):
    from services.background.runner import spawn

    if not (req.insight_id or req.question):
        raise ToolError("give insight_id or question", code="invalid_args", retry="change_request")
    tid = await spawn(kind="workflow", target=f"{ctx.pack}/deep_dive", spawned_by=ctx.principal.actor,
                      args={"params": {"insight_id": req.insight_id, "question": req.question}},
                      thread_id=ctx.thread_id, user_id=ctx.principal.user_id, principal=ctx.principal,
                      tier=ctx.tier, via="action_request_deep_dive")
    return ToolResult(data={"task_id": tid}, provenance=ctx.prov("background tasks"))


class RegWriteReq(Req):
    op: Literal["add_entity", "add_channel", "link_identity", "record_affiliation", "set_status", "merge", "judge",
                "retire", "candidate_decision"]
    args: dict[str, Any] = Field(description="Exact operation arguments: add_entity {id,kind,name,attrs?}; add_channel {node,type,connector_type,config,cadence?}, where node is the existing entity ID and crawl config requires index_urls; link_identity {node,platform,handle,numeric_id?,anchor?}; record_affiliation {person,org,role?,valid_from?}; set_status {id,status}; retire {id}; merge {loser,winner}; judge {a,b,verdict} with same/not_same/unsure; candidate_decision {candidate_id,status,entity?} with open/accepted/rejected. Use open for unresolved discovery.")
    evidence: list[dict[str, Any]] = Field(default_factory=list, max_length=10)
    rationale: str = Field(max_length=1000)
    second_opinion: dict[str, Any] | None = Field(default=None, description="ignored: the tool asks a cross-family "
                                                  "model itself")

    @model_validator(mode="after")
    def required_arguments(self):
        required = {"add_entity": ("id", "kind", "name"),
            "add_channel": ("node", "type", "connector_type", "config"),
            "link_identity": ("node", "platform", "handle"), "record_affiliation": ("person", "org"),
            "set_status": ("id", "status"), "retire": ("id",), "merge": ("loser", "winner"),
            "judge": ("a", "b", "verdict"), "candidate_decision": ("candidate_id", "status")}
        missing = [key for key in required[self.op] if key not in self.args]
        if missing:
            raise ValueError(f"{self.op} args missing {missing}; expected keys {required[self.op]}")
        return self


def _check_evidence(db, evidence: list[dict[str, Any]]) -> str | None:
    """Each quote must appear verbatim in a stored item at its URL (or an evidence row)."""
    from db.platform_models import SourceItem
    from services.verify.quotes import is_verbatim

    if not evidence:
        return "evidence required"
    for e in evidence:
        if e.get("ev_id"):
            from services.evidence import store

            if store.get(db, e["ev_id"]) is None:
                return f"unknown evidence {e['ev_id']}"
            continue
        url, quote = e.get("url"), e.get("quote", "")
        item = db.execute(select(SourceItem).where(SourceItem.url == url)).scalars().first() if url else None
        if item is None or not is_verbatim(quote, item.text or "", min_len=8):
            return f"quote not found verbatim at {url}"
    return None


@tool("action_register_write", request=RegWriteReq, description="The register agent's write tool: add entities, "
      "channels, identities, affiliations; set status; merge/judge. Each op checks evidence, caps and the second-"
      "opinion rule inside the tool; rejections return the reason.", hitl=False, **A)
async def action_register_write(ctx: ToolContext, req: RegWriteReq):
    from services.agents_v2 import register_ops as ro
    from services.kg import register, resolve

    actor = f"agent:{ctx.agent_id or 'register_agent'}@{ctx.principal.user_id}"
    a = req.args
    applied_id = None
    with SessionLocal() as db:
        writes, _ = ro.reject_rate_today(db, ctx.as_of)
        if writes >= MAX_WRITES_PER_DAY:
            raise ToolError("daily write cap (100) reached", code="cap", retry="later")
        tripped = ro.breaker_reason(db, ctx.as_of, op=req.op, args=a)
    if tripped:
        ro.open_breaker(tripped, agent_id=ctx.agent_id or ro.AGENT_ID)
        raise ToolError(f"circuit breaker open: {tripped}; agent paused, ops alerted", code="circuit_open",
                        retry="never")
    # cross-family second opinion, computed by the tool (the agent cannot supply the verdict)
    opinion = None
    needs_opinion = (req.op == "set_status" and a.get("status") == "core") or \
        (req.op == "merge" and not any(e.get("anchor") for e in req.evidence))
    if needs_opinion:
        opinion = await ro.second_opinion(req.op, a, req.evidence, req.rationale, ref={"run_id": ctx.run_id},
                                          pack=ctx.pack)
    with SessionLocal() as db:
        def reject(reason: str):
            register.log(db, action=req.op, args=a, actor=actor, evidence=req.evidence, rationale=req.rationale,
                         outcome="rejected", reject_reason=reason)
            db.commit()
            raise ToolError(reason, code="rejected", retry="change_request")

        needs_evidence = req.op in ("add_entity", "add_channel", "link_identity", "record_affiliation", "merge")
        if needs_evidence and (err := _check_evidence(db, req.evidence)):
            reject(err)
        try:
            if req.op == "add_entity":
                from services.kg.semantic import enabled
                dup = [] if enabled(db) else register.find_by_name(db, a["name"])
                if dup:
                    reject(f"possible duplicate of {dup[0].id}")
                register.upsert_node(db, id=a["id"], kind=a["kind"], name=a["name"], attrs=a.get("attrs") or {},
                                     status="watch", actor=actor, rationale=req.rationale, evidence=req.evidence)
            elif req.op == "add_channel":
                import jsonschema

                from infra.connectors.registry import get_connector_class
                if db.get(Node, a["node"]) is None:
                    reject("channel node must identify an existing Directory record")
                schema = get_connector_class(a["connector_type"]).spec.config_schema
                errors = list(jsonschema.Draft202012Validator(schema).iter_errors(a["config"]))
                if errors:
                    reject("invalid connector configuration: " + errors[0].message)
                channel = register.add_channel(db, node=a["node"], type=a["type"], connector_type=a["connector_type"],
                                     config=a.get("config") or {}, cadence=a.get("cadence"), actor=actor,
                                     evidence=req.evidence, rationale=req.rationale)
                applied_id = channel.id
            elif req.op == "link_identity":
                register.link_identity(db, node=a["node"], platform=a["platform"], handle=a["handle"],
                                       numeric_id=a.get("numeric_id"), anchor=a.get("anchor", "declared"), actor=actor,
                                       evidence=req.evidence)
            elif req.op == "record_affiliation":
                register.record_affiliation(db, person=a["person"], org=a["org"], role=a.get("role"),
                                            valid_from=parse_dt(a.get("valid_from")), actor=actor, evidence=req.evidence)
            elif req.op in ("set_status", "retire"):
                status = "retired" if req.op == "retire" else a["status"]
                if status == "core":
                    if not opinion or opinion.get("verdict") != "agree":
                        reject("promotion to core needs a second model from another family to agree: "
                               f"{(opinion or {}).get('verdict')} ({(opinion or {}).get('reason', '')[:200]})")
                    node = db.get(Node, a["id"])
                    lab = (node.attrs or {}).get("lab") if node else None
                    cores = [n for n in register.register_as_of(db, statuses=("core",))]
                    if len(cores) >= CORE_CAP_TOTAL or (lab and sum(1 for c in cores if (c["attrs"] or {}).get("lab")
                                                                     == lab) >= CORE_CAP_PER_LAB):
                        reject("core cap reached: rank and retire someone first")
                register.set_status(db, a["id"], status, actor=actor, rationale=req.rationale)
            elif req.op == "merge":
                anchored = any(e.get("anchor") for e in req.evidence)
                if not anchored and (not opinion or opinion.get("verdict") != "agree"):
                    reject("a merge needs a strong anchor or a cross-family second opinion that agrees")
                if resolve.implied_verdict(db, a["loser"], a["winner"]) == "not_same":
                    reject("a not_same judgement blocks this merge")
                resolve.judge(db, a["loser"], a["winner"], "same", by=actor, evidence=req.evidence)
                register.merge(db, a["loser"], a["winner"], actor=actor, evidence=req.evidence, rationale=req.rationale)
            elif req.op == "judge":
                resolve.judge(db, a["a"], a["b"], a["verdict"], by=actor, evidence=req.evidence)
            elif req.op == "candidate_decision":
                from db.kg_models import Candidate
                from services.kg import discovery
                if a.get("status") not in {"open", "accepted", "rejected"}:
                    reject("candidate status must be open, accepted, or rejected")
                candidate = db.get(Candidate, a["candidate_id"])
                if candidate is None:
                    reject("candidate not found")
                if a["status"] == "accepted" and (not a.get("entity") or db.get(Node, a["entity"]) is None):
                    reject("accepted candidate requires an existing entity")
                discovery.decide(db, candidate.id, a["status"], entity=a.get("entity"))
                register.log(db, action=req.op, args=a, actor=actor, evidence=req.evidence,
                             rationale=req.rationale)
        except (register.RegisterError, KeyError) as exc:
            reject(str(exc))
        from infra import outbox

        outbox.emit(db, "register_changed", {"pack": ctx.pack, "op": req.op})
        db.commit()
    return ToolResult(data={"applied": req.op, **({"id": applied_id} if applied_id else {}),
                           **({"second_opinion": opinion} if opinion else {})},
                      provenance=ctx.prov("register"))


class MuteReq(Req):
    scope: Literal["lab", "type", "person"]
    value: str
    audience: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    until: str | None = None


@tool("action_mute", capability="watch", request=MuteReq, description="Mute a lab, type or person for the acting user's watchlist and "
      "audience until a date. Personal preference only; never changes rules.", hitl=False, **A)
def action_mute(ctx: ToolContext, req: MuteReq):
    from db.insight_models import Watchlist

    with SessionLocal() as db:
        wl = db.execute(select(Watchlist).where(Watchlist.user_id == ctx.principal.user_id,
                                                Watchlist.name == "default")).scalar_one_or_none()
        if wl is None:
            wl = Watchlist(id=new_id("wl"), user_id=ctx.principal.user_id, name="default")
            db.add(wl)
        wl.muted_types = sorted({*(wl.muted_types or []), f"{req.scope}:{req.value}"})
        db.commit()
    return ToolResult(data={"muted": f"{req.scope}:{req.value}"}, provenance=ctx.prov("watchlists"))


class TrialReq(Req):
    hypothesis: str = Field(max_length=500)
    config: dict[str, Any]


@tool("action_start_trial", capability="quality", request=TrialReq, description="Register a trial (prompt, rule or model change) in the trial "
      "ledger; code decides promotion from the eval gate, never the agent.", **A)
def action_start_trial(ctx: ToolContext, req: TrialReq):
    from services.evals.trials import open_trial

    with SessionLocal() as db:
        t = open_trial(db, hypothesis=req.hypothesis, config=req.config, author=ctx.principal.actor)
        db.commit()
    return ToolResult(data={"trial_id": t.id}, provenance=ctx.prov("trial ledger"))
