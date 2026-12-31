"""Crunchbase API v4 (paid licence): funding rounds and company facts for labs.

Covers what free sources miss for private labs and stealth spinouts:
rounds, lead investors, valuations, headcount band. One entity lookup per
organization returns both the properties and the ``raised_funding_rounds``
card, so a run costs one request per tracked org (counted against
``monthly_request_cap``; 0 by default, so nothing is called until a licence
is configured).

Items:

* ``funding_round``  a round not seen before (by round uuid)
* ``org_change``     a watched property changed (last funding type/date,
  funding total, employee band, number of rounds)

Field and card ids follow the v4 docs; check them against your licence's
field list (``[verify]`` in the capability profile).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from infra.connectors.base import (
    Category,
    ChangeBatch,
    ConnectorError,
    ConnectorSpec,
    ErrorClass,
    Item,
    NotConfigured,
    RateLimit,
    RawRecord,
    Snapshot,
    SourceConnector,
    StreamSpec,
    as_list,
    parse_datetime,
    stable_hash,
)
from infra.connectors.budget import BUDGET_SCHEMA, MonthlyBudget
from infra.connectors.registry import register

API = "https://api.crunchbase.com/v4/data"
ORG_FIELDS = (
    "identifier,short_description,website_url,founded_on,num_employees_enum,last_funding_type,"
    "last_funding_at,funding_total,num_funding_rounds,categories"
)
WATCHED = ("last_funding_type", "last_funding_at", "funding_total", "num_employees_enum", "num_funding_rounds")


def _money(value: Any) -> float | None:
    if isinstance(value, dict):
        v = value.get("value_usd", value.get("value"))
        return float(v) if v is not None else None
    return None


def _names(identifiers: Any) -> list[str]:
    return [i.get("value") for i in identifiers or [] if isinstance(i, dict) and i.get("value")]


@register
class CrunchbaseConnector(SourceConnector):
    spec = ConnectorSpec(
        type="crunchbase",
        name="Crunchbase",
        category=Category.SOURCE,
        description="Funding rounds, valuations and company facts for tracked labs (paid Crunchbase API licence).",
        config_schema={
            "type": "object",
            "properties": {
                "organizations": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Organizations",
                    "description": "Crunchbase permalinks, e.g. anthropic, safe-superintelligence, thinking-machines-lab.",
                    "default": [],
                },
                "api_key": {"type": "string", "title": "API key", "default": "", "secret": True},
                **BUDGET_SCHEMA,
            },
        },
        streams=(
            StreamSpec(
                name="organizations",
                description="New funding rounds and changes in watched company facts",
                sync_mode="snapshot_diff",
                item_kind="funding_round",
            ),
        ),
        auth="api_key",
        cursor="snapshot",
        default_cron="0 6 * * *",
        rate_limit=RateLimit(200, 60, "S", "v4 documents ~200 calls/min; licence quotas vary"),
        cost="paid",
        docs_url="https://data.crunchbase.com/docs/using-entity-lookup-apis",
        status="beta",
        supports_backfill=False,
        icon="dollar",
    )

    def _headers(self) -> dict[str, str]:
        key = (self.secrets.get("api_key") or "").strip()
        if not key:
            raise NotConfigured("Crunchbase api_key is not set", field="api_key")
        return {"X-cb-user-key": key}

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        if stream != "organizations":
            raise ConnectorError(f"Unknown stream '{stream}'", ErrorClass.INVALID)
        budget = MonthlyBudget("Crunchbase", cursor, self.config, self.ctx.now)
        for permalink in dict.fromkeys(o.strip().lower() for o in as_list(self.config.get("organizations")) if o.strip()):
            headers = self._headers()
            budget.reserve(1)
            res = await self.ctx.http.get(
                f"{API}/entities/organizations/{permalink}",
                params={"field_ids": ORG_FIELDS, "card_ids": "raised_funding_rounds"},
                headers=headers,
            )
            budget.spend(1)
            body = res.json() or {}
            props = body.get("properties") or {}
            rounds = (body.get("cards") or {}).get("raised_funding_rounds") or []
            previous = await self.ctx.snapshots.get(stream, permalink)
            seen = set((previous or {}).get("round_ids") or [])
            first_run = previous is None
            records: list[RawRecord] = []
            for r in rounds:
                rid = ((r.get("identifier") or {}).get("uuid")) or stable_hash(r)[:16]
                if rid in seen:
                    continue
                seen.add(rid)
                if first_run and since is None:
                    continue  # baseline: history is stored but not emitted as news
                records.append(RawRecord(stream, f"round:{rid}", {"kind": "funding_round", "org": permalink, "org_props": props, "round": r}))
            watched = {f: props.get(f) for f in WATCHED}
            h = stable_hash(watched)
            if previous is not None and previous.get("watched_hash") != h:
                before = previous.get("watched") or {}
                changes = {f: {"before": before.get(f), "after": watched.get(f)} for f in WATCHED if stable_hash(before.get(f)) != stable_hash(watched.get(f))}
                records.append(
                    RawRecord(
                        stream,
                        f"org:{permalink}:{h[:12]}",
                        {"kind": "org_change", "org": permalink, "org_props": props, "changes": changes, "detected_at": self.ctx.now.isoformat()},
                    )
                )
            yield ChangeBatch(
                records=records,
                cursor={"usage": budget.snapshot()},
                snapshots=[Snapshot(key=permalink, content={"round_ids": sorted(seen), "watched": watched, "watched_hash": h}, stream=stream)],
            )

    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        props = p.get("org_props") or {}
        org_name = (props.get("identifier") or {}).get("value") or p.get("org")
        org_url = f"https://www.crunchbase.com/organization/{p.get('org')}"
        if p.get("kind") == "org_change":
            changed = sorted((p.get("changes") or {}).keys())
            return [
                Item(
                    kind="org_change",
                    external_id=record.external_id,
                    title=f"Crunchbase: {org_name} changed {', '.join(changed)}",
                    url=org_url,
                    text="\n".join(f"{f}: {v['before']!r} -> {v['after']!r}" for f, v in (p.get("changes") or {}).items()),
                    published_at=parse_datetime(p.get("detected_at")),
                    meta={"org": p.get("org"), "org_name": org_name, "changes": p.get("changes"), "platform": "crunchbase"},
                )
            ]
        r = p.get("round") or {}
        ident = r.get("identifier") or {}
        raised = _money(r.get("money_raised"))
        post = _money(r.get("post_money_valuation"))
        leads = _names(r.get("lead_investor_identifiers"))
        title = f"{org_name}: {r.get('investment_type') or 'round'}"
        if raised:
            title += f" ${raised / 1e6:,.0f}M"
        if post:
            title += f" at ${post / 1e9:,.1f}B post"
        return [
            Item(
                kind="funding_round",
                external_id=record.external_id,
                title=title,
                url=f"https://www.crunchbase.com/funding_round/{ident.get('permalink')}" if ident.get("permalink") else org_url,
                text=ident.get("value") or props.get("short_description"),
                published_at=parse_datetime(r.get("announced_on")),
                meta={
                    "org": p.get("org"),
                    "org_name": org_name,
                    "round_uuid": ident.get("uuid"),
                    "investment_type": r.get("investment_type"),
                    "money_raised_usd": raised,
                    "post_money_valuation_usd": post,
                    "lead_investors": leads,
                    "num_investors": r.get("num_investors"),
                    "platform": "crunchbase",
                },
            )
        ]
