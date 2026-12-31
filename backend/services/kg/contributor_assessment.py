"""Model-owned contributor selection from dated public evidence; no weighted importance formula."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from db.kg_models import Affiliation, Channel, ContributorScore, Identity, Node
from db.types import now, sha256


class Assessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    decision: Literal["follow", "background", "unresolved", "automation"]
    founder_or_lead: bool = False
    card_contributor: bool = False
    alumni_12m: bool = False
    importance: int = Field(ge=0, le=100)
    reason: str = Field(min_length=1, max_length=1600)
    evidence_refs: list[str] = Field(min_length=1, max_length=12)


class Assessments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    people: list[Assessment]


async def assess(db, *, as_of: datetime | None = None, candidates=True):
    from services.config.store import ConfigView
    from services.kg import contributors, discovery, register
    from services.llm import gateway
    from services.llm.prompts import parse
    from services.workspaces.runtime import resolve

    cutoff = as_of or now()
    pack = resolve(db).default_pack
    view = ConfigView(db=db, pack=pack)
    cfg = view.body("pack", pack).get("research_decisions") or {}
    prompt = parse(view.body("prompt", cfg.get("contributor_prompt", "contributor_assessment")))
    profile = cfg.get("contributor_profile", "triage")
    model_settings = gateway.resolve_for(profile, view=view).as_dict()
    batch_size = max(1, min(int(cfg.get("contributor_batch_size", 4)), 30))
    limit = max(1, min(int(cfg.get("contributor_limit", 300)), 3000))
    lab_of_conn = dict(db.execute(select(Channel.connection_id, Channel.node_id).where(
        Channel.connection_id.is_not(None), Channel.connector_type == "github")).all())
    identities = dict(db.execute(select(Identity.handle, Identity.node_id).where(Identity.platform == "github",
        Identity.recorded_at <= cutoff, (Identity.superseded_at.is_(None)) | (Identity.superseded_at > cutoff))).all())
    people = {}
    for repo, (conn, std) in contributors._latest_std(db, "contributors", as_of=cutoff).items():
        lab = lab_of_conn.get(conn)
        if not lab:
            continue
        for c in std.get("contributors") or []:
            login = c.get("login")
            if not login:
                continue
            pid = identities.get(login, f"gh:{login}")
            key = f"{lab}|{pid}"
            row = people.setdefault(key, {"id": key, "person": pid, "login": login, "lab": lab,
                "contributions": [], "roles": []})
            row["contributions"].append({"ref": f"https://github.com/{repo}", "account_type": c.get("type"),
                "commits": c.get("commits"), "last_week": c.get("last_week")})
    for aff in db.scalars(select(Affiliation).where(Affiliation.recorded_at <= cutoff,
        (Affiliation.superseded_at.is_(None)) | (Affiliation.superseded_at > cutoff),
        (Affiliation.valid_from.is_(None)) | (Affiliation.valid_from <= cutoff),
        (Affiliation.valid_to.is_(None)) | (Affiliation.valid_to > cutoff))):
        person = db.get(Node, aff.person_id)
        if person is None or person.kind != "person":
            continue
        key = f"{aff.org_id}|{aff.person_id}"
        row = people.setdefault(key, {"id": key, "person": aff.person_id, "name": person.name, "lab": aff.org_id,
            "contributions": [], "roles": []})
        row["roles"].append({"ref": f"affiliation:{aff.id}", "role": aff.role, "source": aff.source})
    # Stable order is processing order, not importance. Receipts allow successive capped runs to advance.
    from db.kg_models import RegisterChangelog
    done = {r.args.get("assessment_hash") for r in db.scalars(select(RegisterChangelog).where(
        RegisterChangelog.action == "contributor_assessment", RegisterChangelog.outcome == "applied"))}
    pending = []
    for key in sorted(people):
        p = people[key]
        p["contributions"] = sorted(p["contributions"], key=lambda c: c["ref"])
        digest = sha256({"evidence": p, "prompt": prompt.ref, "instructions": [prompt.system, prompt.user],
                         "model_settings": model_settings, "schema": Assessments.model_json_schema()})
        if digest not in done:
            pending.append((p, digest))
    out = {"mode": "llm", "people": 0, "key": 0, "candidates": 0, "pending": len(pending),
           "attempted": 0, "unresolved": 0, "structurally_pending": 0,
           "formula": None, "prompt": prompt.ref, "labs": {}}
    for start in range(0, min(limit, len(pending)), batch_size):
        batch = pending[start:min(start + batch_size, limit)]
        out["attempted"] += len(batch)
        result = await gateway.call(profile, prompt,
            {"people": [p for p, _ in batch]}, schema=Assessments, view=view,
            ref={"workflow": "kg.contributors", "step": "assess", "unit": sha256(batch)[:20]})
        if not hasattr(result, "parsed"):
            out["pending_reason"] = getattr(result, "reason", "model_unavailable")
            break
        expected_ids = {p["id"] for p, _ in batch}
        returned_ids = [r.id for r in result.parsed.people]
        invalid_batch = len(returned_ids) != len(set(returned_ids)) or set(returned_ids) != expected_ids
        decisions = {} if invalid_batch else {r.id: r for r in result.parsed.people}
        for person, digest in batch:
            verdict = decisions.get(person["id"])
            refs = {r["ref"] for r in [*person["contributions"], *person["roles"]]}
            pid, lab = person["person"], person["lab"]
            invalid = invalid_batch or verdict is None or not set(verdict.evidence_refs) <= refs
            if invalid or verdict.decision == "unresolved":
                reason = "Invalid contributor response: exact unique input IDs and bound evidence references required." if invalid else verdict.reason
                receipt = {"assessment_hash": digest, "person": pid, "lab": lab,
                    "decision": {"decision": "unresolved", "reason": reason} if invalid else verdict.model_dump(),
                    "evidence": person, "cutoff": cutoff.isoformat(), "call_id": result.call_id,
                    "model": result.model, "prompt_ref": prompt.ref, "model_settings": model_settings,
                    "input_digest": sha256({"people": [p for p, _ in batch]})}
                if invalid:
                    receipt["invalid_response"] = result.parsed.model_dump()
                register.log(db, action="contributor_assessment", args=receipt,
                    actor="llm:contributor_assessment", rationale=reason, outcome="pending",
                    evidence=[{"ref": ref} for ref in sorted(refs)], model=result.model, prompt_ref=prompt.ref)
                out["structurally_pending" if invalid else "unresolved"] += 1
                continue
            row = db.get(ContributorScore, (pid, lab))
            if row is None:
                row = ContributorScore(person_id=pid, lab_id=lab)
                db.add(row)
            row.founder_or_lead = verdict.founder_or_lead
            row.card_contributor, row.alumni_12m = verdict.card_contributor, verdict.alumni_12m
            row.key, row.computed_at = verdict.decision == "follow", now()
            # Legacy activity fields are no longer passed off as a model priority.
            row.output_share, row.output_rank_pct = 0.0, None
            receipt = {"assessment_hash": digest, "person": pid, "lab": lab,
                       "decision": verdict.model_dump(), "evidence": person, "cutoff": cutoff.isoformat(),
                       "call_id": result.call_id, "model": result.model, "prompt_ref": prompt.ref,
                       "model_settings": model_settings, "input_digest": sha256({"people": [p for p, _ in batch]})}
            register.log(db, action="contributor_assessment", args=receipt, actor="llm:contributor_assessment",
                rationale=verdict.reason, evidence=[{"ref": ref} for ref in verdict.evidence_refs],
                model=result.model, prompt_ref=prompt.ref)
            if row.key and pid.startswith("gh:") and candidates:
                c = discovery.add_candidate(db, kind="person", name=person["login"], source="llm_contributor",
                    linked_entity=lab, evidence=receipt,
                    features={"semantic_decision": True, "llm_importance": verdict.importance,
                              "github": person["login"], "reason": verdict.reason})
                out["candidates"] += int(c is not None)
            out["people"] += 1
            out["key"] += int(row.key)
            out["pending"] -= 1
        db.commit()
    return out
