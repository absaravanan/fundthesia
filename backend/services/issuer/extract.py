"""Extraction: located windows → tool-less cheap reader → code verification → evidence rows.

Split of responsibility:
- the model turns disclosure prose into typed facts (what a regex cannot do: units, roles, dates in prose);
- code decides what survives: the quote must be verbatim in the retained document, and every number the fact carries
  must appear in its quote. A fact that fails is kept in the run report with its reason, never in the evidence store.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from services.issuer.locate import chunks, windows

PROMPT_PATH = Path(__file__).parent / "prompts" / "capital_structure_reader.md"
PRODUCER = "issuer:capital_structure_reader@3"
CALC_ROLES = {
    "cash", "restricted_cash", "debt_principal", "convertible_principal", "undrawn_financing", "new_financing",
    "atm_capacity", "atm_used", "equity_raised", "capex_committed", "capex_guided", "capex_paid", "prepayment",
    "contract_value", "funding_total", "convertible_repurchased", "basic_shares", "award_shares", "award_reserve",
    "shares_issuable", "buyback", "conversion_terms", "capped_call", "milestone", "delay", "risk", "other"}
DOLLAR_ROLES = {"cash", "restricted_cash", "debt_principal", "convertible_principal", "convertible_repurchased",
                "undrawn_financing", "new_financing", "funding_total", "atm_capacity", "atm_used", "capex_committed",
                "capex_guided", "capex_paid", "prepayment", "contract_value", "buyback"}
SHARE_ROLES = {"basic_shares", "award_shares", "award_reserve", "shares_issuable"}
SCALES = {"units": 1.0, "thousands": 1e3, "millions": 1e6, "billions": 1e9}


class CapitalFact(BaseModel):
    model_config = ConfigDict(extra="ignore")
    calc_role: str
    subject: str = ""
    quote: str
    amount: float | None = None
    amount_scale: str | None = None
    currency: str | None = None
    as_of: str | None = None
    target_date: str | None = None
    rate: float | None = None
    conversion_rate: float | None = None
    conversion_price: float | None = None
    capacity: float | None = None
    capacity_unit: str | None = None
    status: str | None = None
    is_total: bool | None = None
    note: str | None = None


class CapitalFacts(BaseModel):
    model_config = ConfigDict(extra="ignore")
    facts: list[CapitalFact] = Field(default_factory=list, max_length=40)


def load_prompt():
    from services.llm.prompts import parse

    raw = PROMPT_PATH.read_text()
    _, front, text = raw.split("---", 2)
    import yaml

    return parse({"front": yaml.safe_load(front), "text": text.strip()})


_NUM = re.compile(r"(?<![A-Za-z0-9-])\d[\d,]*(?:\.\d+)?")


def numbers_in(text: str) -> list[float]:
    out = []
    for m in _NUM.finditer(text):
        token = m.group(0).rstrip(",")
        try:
            out.append(float(token.replace(",", "")))
        except ValueError:
            continue
    return out


def _present(value: float | None, nums: list[float]) -> bool:
    if value is None:
        return True
    # sign is presentation ("$(23.7)m", "-23.7"); the magnitude must be in the quote
    return any(abs(n - abs(value)) <= max(1e-9, abs(value) * 0.005) for n in nums)


def check_fact(fact: CapitalFact, source_text: str) -> str | None:
    """Reason the fact must be rejected, or None. Pure function, unit-tested."""
    from services.verify.quotes import normalise

    if fact.calc_role not in CALC_ROLES:
        return f"unknown calc_role {fact.calc_role!r}"
    q = normalise(fact.quote)
    if len(q) < 20:
        return "quote too short"
    if "..." in fact.quote or "…" in fact.quote:
        return "quote contains an ellipsis"
    if q not in normalise(source_text):
        return "quote not verbatim in source"
    nums = numbers_in(q)
    for name in ("amount", "rate", "conversion_rate", "conversion_price", "capacity"):
        if not _present(getattr(fact, name), nums):
            return f"{name} {getattr(fact, name)} not in quote"
    if fact.amount is not None and fact.calc_role in DOLLAR_ROLES | SHARE_ROLES:
        if (fact.amount_scale or "units") not in SCALES:
            return f"amount_scale {fact.amount_scale!r} invalid for {fact.calc_role}"
        if fact.calc_role in SHARE_ROLES and fact.currency and fact.currency.upper() not in ("", "NONE", "SHARES"):
            return f"share role {fact.calc_role} given a currency amount"
        if fact.calc_role in DOLLAR_ROLES and not re.search(r"[$€£]|\b(usd|dollars?|eur|a\$|aud)\b", q, re.I):
            return f"dollar role {fact.calc_role} without a currency in quote"
    return None


def scaled(fact: dict[str, Any]) -> float | None:
    if fact.get("amount") is None or (fact.get("amount_scale") or "units") not in SCALES:
        return None
    return float(fact["amount"]) * SCALES.get(fact.get("amount_scale") or "units", 1.0)


@dataclass
class DocReport:
    item_id: str
    title: str
    chars: int
    sent_chars: int
    calls: int = 0
    cost_usd: float = 0.0
    kept: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)
    abstained: list[str] = field(default_factory=list)


async def extract_document(db, item, *, issuer: str, ticker: str, budget_chars: int = 30_000,
                           run_id: str | None = None) -> DocReport:
    """Extract, verify and store facts of one retained filing document. Idempotent: evidence ids are content
    addressed and LLM answers are cached on (prompt, model, text)."""
    from services.evidence import store as evidence
    from services.llm import gateway

    text = item.text or ""
    ws = windows(text, budget_chars=budget_chars)
    parts = chunks(text, ws)
    meta = item.meta or {}
    label = " ".join(x for x in (meta.get("form"), meta.get("exhibit_type"), meta.get("filing_date"),
                                  meta.get("primary_document")) if x)
    report = DocReport(item_id=item.item_id, title=item.title or "", chars=len(text),
                       sent_chars=sum(len(p) for _, p in parts))
    prompt = load_prompt()
    for _offset, part in parts:
        res = await gateway.call("extract", prompt, {"issuer": issuer, "document": label, "text": part},
                                 schema=CapitalFacts, ref={"run_id": run_id, "workflow": "issuer_deep_dive",
                                                           "step": "extract", "source": item.item_id})
        report.calls += 1
        if not res:
            report.abstained.append(f"{getattr(res, 'reason', '?')}: {getattr(res, 'detail', '')[:200]}")
            continue
        report.cost_usd += res.cost_usd
        for fact in res.parsed.facts:
            reason = check_fact(fact, text)
            row = fact.model_dump()
            if reason:
                report.rejected.append({**row, "reason": reason})
                continue
            quote_ev = evidence.put(db, kind="quote", value=_verbatim(fact.quote, text), source_item_id=item.item_id,
                                    producer=PRODUCER, run_id=run_id, visibility="workspace")
            value = {**row, "ticker": ticker.upper(), "issuer": issuer, "document": label,
                     "form": meta.get("form"), "exhibit_type": meta.get("exhibit_type"),
                     "filing_date": meta.get("filing_date"), "accession": meta.get("accession"),
                     "scaled_amount": scaled(row)}
            fact_ev = evidence.put(db, kind="tool_result", value=value, producer=PRODUCER, inputs=[quote_ev.id],
                                   run_id=run_id, url=item.url, published_at=item.published_at,
                                   available_at=item.available_at, visibility="workspace",
                                   meta={"issuer_fact": True, "ticker": ticker.upper(), "calc_role": fact.calc_role,
                                         "quote_evidence": quote_ev.id, "source_item_id": item.item_id})
            report.kept.append({**value, "evidence_id": fact_ev.id, "quote_evidence_id": quote_ev.id})
        db.commit()
    return report


def _verbatim(quote: str, text: str) -> str:
    """The exact source substring for a normalised-equal quote (keeps the evidence span exact when possible)."""
    if quote in text:
        return quote
    from services.verify.quotes import normalise

    target = normalise(quote)
    # slide over candidate starts sharing the first word; bounded work for long documents
    first = quote.strip().split(" ")[0]
    for m in re.finditer(re.escape(first), text):
        for extra in (0, 20, 60, 120):
            cand = text[m.start(): m.start() + len(quote) + extra]
            if normalise(cand).startswith(target):
                # trim to the shortest prefix that still normalises to the quote
                for end in range(len(quote) - 5, len(cand) + 1):
                    if normalise(cand[:end]) == target:
                        return cand[:end]
    return quote
