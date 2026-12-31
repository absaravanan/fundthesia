"""Optional model-owned intake before expensive attribution and event assignment.

This stage records grounded dispositions, never substitutes a lexical relevance
filter. Uncertainty is admitted; invalid decisions remain pending and retryable.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator
from sqlalchemy import select

from db.platform_models import Connection, SourceItem
from db.types import now, sha256
from services.evidence.snapshots import as_of
from services.llm.types import Abstain


class IntakeDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str
    disposition: Literal["process", "background", "exclude", "uncertain"]
    rationale: str = Field(min_length=1, max_length=500)
    evidence_quotes: list[str] = Field(min_length=1, max_length=3)
    context_sufficient: bool
    tags: list[str] = Field(default_factory=list, max_length=6)


class IntakeBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_ids: ClassVar[set[str]] = set()
    items: list[IntakeDecision]

    @model_validator(mode="after")
    def exact_ids(self):
        ids = [item.item_id for item in self.items]
        if self.expected_ids and (set(ids) != self.expected_ids or len(ids) != len(self.expected_ids)):
            raise ValueError("Every supplied item_id must appear exactly once")
        return self


def schema_for(ids):
    row = create_model("BoundIntakeDecision", __base__=IntakeDecision, item_id=(Literal[tuple(ids)], ...))
    schema = create_model(
        "BoundIntakeBatch", __base__=IntakeBatch, items=(list[row], Field(min_length=len(ids), max_length=len(ids)))
    )
    schema.expected_ids = set(ids)
    return schema


async def screen(ctx, item_ids: list[str]) -> list[str]:
    from services.insights.semantic import settings
    from services.kg.semantic import attribution_quote_field

    cfg = settings(ctx)
    size = max(1, min(int(cfg.get("intake_batch_size", 8)), 16))
    concurrency = max(1, min(int(cfg.get("intake_concurrency", 4)), 32))
    chars = max(1000, min(int(cfg.get("intake_context_chars", 6000)), 20000))
    prompt = cfg.get("intake_prompt", "semantic_intake")
    profile = cfg.get("intake_profile", "triage")
    prompt_object = replace(ctx.prompt(prompt), role=profile)
    prompt_ref = prompt_object.ref
    from services.llm.gateway import resolve_for

    model_settings = resolve_for(
        profile,
        view=ctx.view,
        block_llm=ctx.impl.get("llm"),
        run_override=ctx.params.get("llm_override"),
        tier="reader",
    ).as_dict()
    rows = []
    cached = {}
    decisions = {}
    pending = []
    loaded = set()
    repair_limit = max(0, min(int(cfg.get("intake_repair_attempts", 2)), 2))
    with ctx.session() as db:
        from services.workspaces.runtime import resolved_settings

        audiences = resolved_settings(db).get("audiences") or []
        for item in db.scalars(select(SourceItem).where(SourceItem.item_id.in_(item_ids))):
            loaded.add(item.item_id)
            visible = as_of(db, item, ctx.clock)
            if visible is None:
                pending.append({"unit": item.item_id, "reason": "intake source unavailable at cutoff"})
                continue
            connection = db.get(Connection, item.connection_id)
            source = {
                "item_id": item.item_id,
                "title": visible.title or "",
                "text": (visible.text or "")[:chars],
                "url": visible.url,
                "kind": visible.kind,
                "connector": visible.connector_type,
                "published_at": str(visible.published_at) if visible.published_at else None,
                "observed_at": str(item.available_at),
                "truncated": len(visible.text or "") > chars,
                "configured_channel_entity": (connection.meta or {}).get("entity") if connection else None,
                "source_digest": visible.content_hash,
                "text_digest": sha256(visible.text or ""),
                "raw_id": visible.raw_id,
            }
            inputs = {
                "source": source,
                "audiences": audiences,
                "as_of": ctx.clock.as_of.isoformat(),
                "clock_mode": ctx.clock.mode,
                "prompt": prompt_ref,
                "prompt_body": prompt_object.__dict__,
                "model_settings": model_settings,
                "decision_schema": IntakeDecision.model_json_schema(),
            }
            digest = sha256(inputs)
            old = ((item.meta or {}).get("model_intake") or {}).get(ctx.namespace) or {}
            if old.get("input_hash") == digest and old.get("status") == "accepted":
                cached[item.item_id] = old
            else:
                old_repair = old.get("repair_context") or {}
                rejected = old.get("decision") or old_repair.get("prior_rejected_decision")
                validation_errors = old.get("validation_errors") or []
                if not any("quote" in error for error in validation_errors):
                    validation_errors = old_repair.get("validation_errors") or []
                if (old.get("input_hash") == digest and old.get("status") == "pending"
                        and rejected and any("quote" in error for error in validation_errors)):
                    attempt = int(old.get("repair_attempt", 0)) + 1
                    if attempt > repair_limit:
                        pending.append({"unit": item.item_id, "reason": "intake repair limit reached; explicit review required"})
                        continue
                    # Added only after hashing the unchanged source/model contract:
                    # accepted decisions keep their cache identity. The rendered
                    # reader input and gateway cache now include rejected evidence.
                    source["repair_context"] = {"attempt": attempt,
                        "instruction": "Prior answer failed validation. Return a fresh decision grounded only in exact title/text/full URL fields; do not copy an invalid quotation.",
                        "prior_rejected_decision": rejected,
                        "validation_errors": validation_errors,
                        "prior_call_id": old.get("call_id") or old_repair.get("prior_call_id")}
                rows.append((source, digest))
    pending.extend({"unit": iid, "reason": "intake source item missing"} for iid in set(item_ids) - loaded)
    jobs = [rows[start : start + size] for start in range(0, len(rows), size)]

    async def read(batch):
        inputs = {
            "items": [x[0] for x in batch],
            "audiences": audiences,
            "as_of": ctx.clock.as_of.isoformat(),
            "clock_mode": ctx.clock.mode,
        }
        try:
            from services.llm import gateway

            result = await gateway.call(
                profile,
                prompt_object,
                inputs,
                schema=schema_for([x[0]["item_id"] for x in batch]),
                ref=ctx.ref(
                    unit="intake-" + sha256(inputs)[:20],
                    cache_context={"pack": ctx.view.pack, "clock": ctx.clock.to_dict()},
                ),
                view=ctx.view,
                block_llm=ctx.impl.get("llm"),
                overrides=ctx.params.get("llm_override"),
                tier="reader",
            )
        except Exception as exc:
            result = Abstain(reason=f"model unavailable:{type(exc).__name__}")
        return batch, inputs, result

    for start in range(0, len(jobs), concurrency):
        results = await asyncio.gather(*(read(batch) for batch in jobs[start : start + concurrency]))
        for batch, inputs, result in results:
            answers = {x.item_id: x for x in result.parsed.items} if hasattr(result, "parsed") else {}
            with ctx.session() as db:
                for source, digest in batch:
                    iid = source["item_id"]
                    answer = answers.get(iid)
                    errors = []
                    if answer is None:
                        errors.append(getattr(result, "reason", "missing model decision"))
                    elif not all(attribution_quote_field(source, q) for q in answer.evidence_quotes):
                        errors.append("intake quote not in supplied immutable source fields")
                    record = {
                        "status": "pending" if errors else "accepted",
                        "input_hash": digest,
                        "prompt": prompt_ref,
                        "source_digest": source["source_digest"],
                        "text_digest": source["text_digest"],
                        "raw_id": source["raw_id"],
                        "as_of": ctx.clock.as_of.isoformat(),
                        "clock_mode": ctx.clock.mode,
                        "observed_at": now().isoformat(),
                        "validation_errors": errors,
                        "run_id": ctx.run_id,
                        "repair_attempt": max(0, (source.get("repair_context") or {}).get("attempt", 0)
                            - (1 if answer is None and source.get("repair_context") else 0)),
                        "repair_context": source.get("repair_context"),
                        "context_chars": len(source["text"]),
                        "source_url": source["url"],
                        "capture_cutoff": ctx.clock.capture_cutoff.isoformat() if ctx.clock.capture_cutoff else None,
                    }
                    if answer is not None:
                        record["decision"] = answer.model_dump()
                    record.update(
                        call_id=getattr(result, "call_id", None),
                        model=getattr(result, "model", None),
                        call_input_digest=sha256(inputs),
                        schema_digest=sha256(schema_for([x[0]["item_id"] for x in batch]).model_json_schema()),
                    )
                    if not errors:
                        record.update(
                            call_id=result.call_id,
                            model=result.model,
                            call_input_digest=sha256(inputs),
                            schema_digest=sha256(schema_for([x[0]["item_id"] for x in batch]).model_json_schema()),
                        )
                        # The model explicitly marks insufficient context. It cannot become
                        # a terminal exclusion merely because the transport truncated input.
                        disposition = answer.disposition if answer.context_sufficient else "uncertain"
                        record["effective_disposition"] = disposition
                        record["quote_provenance"] = [
                            {"quote": q, "quoted_field": attribution_quote_field(source, q)}
                            for q in answer.evidence_quotes
                        ]
                        decisions[iid] = record
                    else:
                        pending.append({"unit": iid, "reason": "; ".join(errors)})
                    item = db.get(SourceItem, iid)
                    prior = ((item.meta or {}).get("model_intake") or {}).get(ctx.namespace)
                    history = list((item.meta or {}).get("model_intake_history") or [])
                    if prior:
                        history.append({"namespace": ctx.namespace, **prior})
                    item.meta = {
                        **(item.meta or {}),
                        "model_intake": {**((item.meta or {}).get("model_intake") or {}), ctx.namespace: record},
                        "model_intake_history": history,
                    }
    decisions = {**cached, **decisions}
    admitted = [
        iid for iid in item_ids if decisions.get(iid, {}).get("effective_disposition") in ("process", "uncertain")
    ]
    terminal = [
        iid for iid in item_ids if decisions.get(iid, {}).get("effective_disposition") in ("background", "exclude")
    ]
    ctx.notes["intake"] = {
        "mode": "llm",
        "selected": len(item_ids),
        "admitted": len(admitted),
        "terminal_intake": len(terminal),
        "pending": len(pending),
        "cached": len(cached),
        "dispositions": {iid: row["effective_disposition"] for iid, row in decisions.items()},
        "terminal_item_ids": terminal,
        "admitted_item_ids": admitted,
        "prompt": prompt_ref,
        "note": "Terminal background/exclude is a model intake disposition, not a fully extracted finding.",
    }
    if pending:
        ctx.notes.setdefault("pending", []).extend(pending)
    return admitted
