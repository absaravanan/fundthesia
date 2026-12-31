"""``issuer.*``: verified capital-structure facts and deterministic funding / dilution / delay calculators.

Facts are produced by ``services.issuer.extract`` (tool-less reader + quote/number verification) and stored as
evidence; these tools only read them and compute. The agent decides what matters; the code does the arithmetic.
"""

from __future__ import annotations

from typing import Any

from pydantic import Field
from sqlalchemy import select

from db.base import SessionLocal
from db.data_models import Evidence
from services.agents_v2.tools.base import Req, ToolContext, ToolError, ToolResult, tool

D = dict(family="data", provider="SEC EDGAR filings via issuer extraction", as_of_aware=True, evidence=True)


def load_facts(db, ticker: str, *, as_of=None, roles: list[str] | None = None,
               exclude: list[str] | None = None) -> list[dict[str, Any]]:
    from services.issuer.extract import PRODUCER

    # Only the current extractor version: a prompt change re-extracts rather than mixing two schemas.
    stmt = select(Evidence).where(Evidence.kind == "tool_result", Evidence.producer == PRODUCER,
                                  Evidence.meta["issuer_fact"].astext == "true",
                                  Evidence.meta["ticker"].astext == ticker.upper())
    if as_of is not None:
        stmt = stmt.where(Evidence.available_at <= as_of)
    out, seen = [], set()
    for ev in db.scalars(stmt.order_by(Evidence.available_at.desc())):
        v = dict(ev.value or {})
        if roles and v.get("calc_role") not in roles:
            continue
        if exclude and ev.id in exclude:
            continue
        # The same statement repeated in a later filing is one fact; keep the newest filing's copy.
        key = (v.get("calc_role"), (v.get("subject") or "").lower(), v.get("scaled_amount"), v.get("as_of"),
               v.get("target_date"), v.get("conversion_rate"), v.get("conversion_price"))
        if key in seen:
            continue
        seen.add(key)
        out.append({**v, "evidence_id": ev.id})
    return out


def _compact(f: dict[str, Any]) -> dict[str, Any]:
    keep = ("evidence_id", "calc_role", "subject", "amount", "amount_scale", "currency", "scaled_amount", "as_of",
            "target_date", "rate", "conversion_rate", "conversion_price", "capacity", "capacity_unit", "status",
            "is_total", "form", "exhibit_type", "filing_date", "quote")
    return {k: f.get(k) for k in keep if f.get(k) not in (None, "")}


class FactsReq(Req):
    ticker: str
    roles: list[str] = Field(default_factory=list, max_length=20,
                             description="calc_role filter, e.g. convertible_principal, conversion_terms, atm_capacity, "
                                         "capex_guided, milestone, delay, cash, basic_shares, contract_value, risk")
    subject_contains: str | None = Field(default=None, max_length=80)
    limit: int = Field(default=40, ge=1, le=80)


@tool("issuer_facts", request=FactsReq, description="Verified capital-structure facts for a listed issuer (financing, "
      "converts, ATM, capex, cash, shares, milestones, contracts, stated delays), each with its verbatim filing quote, "
      "filing date and evidence id. Use before stating any funding, dilution or timeline number; cite the evidence_id.",
      max_calls=12, offload_large_results=False, **D)
def issuer_facts(ctx: ToolContext, req: FactsReq):
    with SessionLocal() as db:
        facts = load_facts(db, req.ticker, as_of=ctx.as_of, roles=req.roles or None)
    if req.subject_contains:
        facts = [f for f in facts if req.subject_contains.lower() in (f.get("subject") or "").lower()]
    if not facts:
        raise ToolError("no verified facts for this issuer yet; run the issuer deep-dive extraction", code="no_data",
                        retry="later")
    facts = sorted(facts, key=lambda f: (f.get("filing_date") or "", f.get("calc_role") or ""), reverse=True)
    return ToolResult(data={"ticker": req.ticker.upper(), "count": len(facts), "facts": [_compact(f) for f in facts[:req.limit]],
                            "truncated": len(facts) > req.limit},
                      inputs=[f["evidence_id"] for f in facts[:req.limit]],
                      provenance=ctx.prov("SEC EDGAR", subject=req.ticker, method="verified extraction"))


class RiskReq(Req):
    ticker: str
    price_grid: list[float] = Field(default_factory=list, max_length=8,
                                    description="Share prices for the dilution scenarios; default derives from conversion prices")
    exclude_evidence_ids: list[str] = Field(default_factory=list, max_length=40,
                                            description="Facts to leave out (duplicates, superseded or misclassified)")


@tool("issuer_risk", request=RiskReq, description="Deterministic funding gap, dilution waterfall (converts, ATM, awards "
      "over a price grid) and milestone drift for a listed issuer from its verified facts, with the rubric, the input "
      "evidence ids and the missing inputs. Re-run with exclude_evidence_ids when a fact is duplicated or misread.",
      max_calls=8, offload_large_results=False, **D)
def issuer_risk(ctx: ToolContext, req: RiskReq):
    from services.issuer.risk import assess

    with SessionLocal() as db:
        facts = load_facts(db, req.ticker, as_of=ctx.as_of, exclude=req.exclude_evidence_ids)
    if not facts:
        raise ToolError("no verified facts for this issuer yet", code="no_data", retry="later")
    result = assess(facts, req.price_grid or None)
    ids = sorted({i for part in ("funding", "dilution", "delay") for i in _walk_ids(result[part])})
    return ToolResult(data=result, inputs=ids,
                      provenance=ctx.prov("issuer risk calculators", subject=req.ticker, method="deterministic"))


def _walk_ids(node: Any) -> list[str]:
    out: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("evidence_id", "basic_evidence") and isinstance(v, str):
                out.append(v)
            elif k == "evidence_ids" and isinstance(v, list):
                out.extend(x for x in v if isinstance(x, str))
            else:
                out.extend(_walk_ids(v))
    elif isinstance(node, list):
        for v in node:
            out.extend(_walk_ids(v))
    return out
