"""Import pinned public disclosures through the normal immutable portfolio workflow.

No network fetch, guessed weights, retrospective backdating, or graph-only holdings.
The catalogue is a curated extraction; source bytes and disclosed name/weight pairs
are checked before it can become an accepted partial snapshot.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from db.base import SessionLocal
from db.kg_models import Node
from db.types import now, sha256
from infra.workspace import WorkspaceAuthority, workspace_scope
from services.auth import Principal, workspace_principal
from services.investments import access
from services.investments.contracts import PortfolioImportRequest
from services.kg import register
from services.portfolio import imports

CATALOGUE = Path(__file__).resolve().parents[3] / "data" / "bit-capital" / "catalogue.json"
# The catalogue includes the ETF wrapper. Its public documentation identifies a
# share class of the flagship, so never import it as a second independent book.
SHARE_CLASSES = {
    "fund:bit_global_technology_leaders_active_ucits_etf": "fund:bit_global_technology_leaders",
}


def inspect_catalogue(path: Path = CATALOGUE, fund_id: str | None = None) -> dict:
    data = json.loads(path.read_text())
    checked, skipped = [], []
    for fund in data["funds"]:
        if fund_id and fund["id"] != fund_id:
            continue
        if fund["id"] in SHARE_CLASSES:
            skipped.append({"fund_id": fund["id"], "reason": "share_class", "portfolio_fund": SHARE_CLASSES[fund["id"]]})
            continue
        if not fund.get("holdings"):
            skipped.append({"fund_id": fund["id"], "reason": "no_public_holdings"})
            continue
        if fund.get("holdings_scope") != "top_10" or fund.get("sample"):
            raise ValueError(f"Unsupported or sample disclosure: {fund['id']}")
        source = fund["factsheets"][0]
        pdf = (path.parent / source["file"]).resolve()
        if pdf.parent != path.parent.resolve():
            raise ValueError("Disclosure must be a sibling of the catalogue")
        actual = hashlib.sha256(pdf.read_bytes()).hexdigest()
        if actual != source["sha256"]:
            raise ValueError(f"Source checksum mismatch: {pdf.name}")
        from pdfminer.high_level import extract_text
        text = extract_text(pdf)
        day = datetime.fromisoformat(fund["holdings_as_of"]).strftime("%d.%m.%Y")
        if day not in text:
            raise ValueError(f"Holdings effective date not found in {pdf.name}")
        for holding in fund["holdings"]:
            # Structural support check only. The curated extraction identifies the
            # security; this check does not infer issuers or importance from text.
            weight = Decimal(str(holding["weight"])).quantize(Decimal("0.000000000001"))
            name_pattern = r"\s+".join(re.escape(word) for word in holding["name"].split())
            percent = f"{weight * 100:.1f}"
            # PDF extraction may put the column's weights apart from its names.
            # Keep full source and page reference; both must exist verbatim.
            if not re.search(name_pattern, text, re.I) or not re.search(re.escape(percent) + r"\s*%", text):
                raise ValueError(f"Disclosed name/weight not found: {holding['name']} {percent}% in {pdf.name}")
        checked.append({"fund": fund, "source": {"url": source["url"], "sha256": actual,
            "document": pdf.name, "page": 2, "effective_at": fund["holdings_as_of"],
            "catalogue_captured_at": data.get("retrieved_at"), "publication_date": None,
            "publication_date_status": "not_established", "scope": "top_10",
            "extraction": "curated_catalogue_checked_against_pinned_pdf",
            "limitation": "Partial public disclosure, not the current complete book. Publication timing is not established."}})
    if fund_id and not checked and not skipped:
        raise ValueError("Fund is absent from the pinned public catalogue")
    return {"checked": checked, "skipped": skipped, "catalogue_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def import_catalogue(db, principal, *, path: Path = CATALOGUE, fund_id: str | None = None, accept: bool = False):
    access.writer(db, principal, role="operator", permission="console:manage_connectors")
    checked = inspect_catalogue(path, fund_id)
    result = {"imports": [], "skipped": checked["skipped"], "catalogue_sha256": checked["catalogue_sha256"]}
    captured = now()
    for entry in checked["checked"]:
        fund, source = entry["fund"], entry["source"]
        register.upsert_node(db, id=fund["id"], kind="fund", name=fund["name"], pack="frontier", status="core",
            actor=principal.actor, attrs={"source_url": fund["source_url"], "isins": fund["isins"], "sample": False,
                "holdings_scope": "top_10", "holdings_as_of": fund["holdings_as_of"]}, recorded_at=captured)
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=["instrument_id", "ticker", "weight", "asset_class", "currency"])
        writer.writeheader()
        for holding in fund["holdings"]:
            identifier = "instrument:" + holding["security_key"].upper()
            existing = db.get(Node, identifier)
            declared_ticker = holding.get("ticker")
            # Namespaced disclosure-only IDs deliberately have no invented ticker.
            attrs = {"asset_class": holding.get("asset_class", "unspecified"), "sample": False,
                "ticker": declared_ticker,
                "identity_source": source["url"], "identity_status": "curated" if declared_ticker else "disclosure_only"}
            if declared_ticker:
                if existing and existing.attrs.get("ticker") not in (None, declared_ticker):
                    raise ValueError(f"Existing instrument conflicts with disclosed identity: {identifier}")
                attrs["ticker"] = declared_ticker
            register.upsert_node(db, id=identifier, kind="instrument", name=holding["name"], attrs=attrs,
                pack="frontier", status="watch", actor=principal.actor, recorded_at=captured)
            writer.writerow({"instrument_id": identifier, "ticker": declared_ticker or "",
                "weight": str(Decimal(str(holding["weight"])).quantize(Decimal("0.000000000001"))),
                "asset_class": holding.get("asset_class", "unspecified"), "currency": "EUR"})
        # Currency is NAV reporting currency; no security market values are supplied.
        provenance = {**source, "catalogue_sha256": checked["catalogue_sha256"], "currency_basis": "fund_NAV_reporting_currency"}
        body = PortfolioImportRequest(fund_id=fund["id"], source_name="BIT Capital public factsheets",
            filename=source["document"] + ".csv", csv_text=output.getvalue(),
            effective_at=datetime.fromisoformat(fund["holdings_as_of"]).replace(tzinfo=timezone.utc),
            scope="partial_disclosure", base_currency="EUR", weight_basis="fraction", sample=False,
            source_provenance=provenance, idempotency_key="public-bitcap:" + sha256([fund["id"], source["sha256"], output.getvalue()])[:48])
        staged = imports.stage(db, body, principal)
        record = {"fund_id": fund["id"], "import_id": staged.id, "valid": staged.validation.valid,
            "errors": [issue.model_dump() for issue in staged.validation.errors], "snapshot_id": staged.snapshot_id,
            "effective_at": body.effective_at.isoformat(), "source": provenance}
        if accept and staged.validation.valid:
            snapshot = imports.accept(db, staged.id, staged.revision, principal)
            record["snapshot_id"] = snapshot.id
        result["imports"].append(record)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", default="frontier")
    parser.add_argument("--user", help="Existing writable operator/admin member")
    parser.add_argument("--fund")
    parser.add_argument("--accept", action="store_true")
    parser.add_argument("--inspect", action="store_true", help="Validate source files without a database")
    args = parser.parse_args()
    if args.inspect:
        result = inspect_catalogue(fund_id=args.fund)
        print(json.dumps({"checked": [{"fund_id": row["fund"]["id"], "positions": len(row["fund"]["holdings"]),
            "source": row["source"]} for row in result["checked"]], "skipped": result["skipped"]}, indent=2))
        return
    if not args.user:
        parser.error("--user is required to stage or accept holdings")
    from db.auth_models import User
    with workspace_scope(args.workspace, args.user):
        with SessionLocal() as db:
            user = db.get(User, args.user)
            if user is None:
                raise ValueError("User does not exist")
            principal = workspace_principal(db, Principal(user.user_id, user.role, tuple(user.audiences), user.read_only), args.workspace)
        with workspace_scope(args.workspace, args.user, authority=WorkspaceAuthority.for_principal(principal)):
            with SessionLocal() as db:
                result = import_catalogue(db, principal, fund_id=args.fund, accept=args.accept)
                db.commit()
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
