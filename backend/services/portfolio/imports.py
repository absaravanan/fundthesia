"""Staged holdings reconciliation, explicit acceptance, and immutable snapshot reads."""
import csv
import io
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from itertools import islice

from fastapi import HTTPException
from sqlalchemy import func, or_, select

from db.investment_models import PortfolioImport, PortfolioPosition, PortfolioSnapshot
from db.kg_models import Node
from db.types import new_id, now, sha256
from infra.workspace import current_scope
from services.auth import Principal
from services.files import blobs
from services.investments.contracts import (
    Coverage,
    ImportedPosition,
    ImportIssue,
    ImportValidation,
    PortfolioContextView,
    PortfolioImportRequest,
    PortfolioImportView,
    PortfolioSnapshotView,
)

FIELDS = {"instrument_id", "ticker", "weight", "quantity", "market_value", "currency", "name", "asset_class"}
MAX_ROWS = 5000
VALIDATION_VERSION = 'portfolio-csv/2'
TOLERANCE = Decimal("0.0001")


def require_fund(db, fund_id):
    fund = db.get(Node, fund_id)
    if fund is None or fund.kind != "fund" or fund.redirect_to:
        raise HTTPException(404, "Fund not found in this workspace")
    return fund


def require_importer(p: Principal):
    if p.workspace_id != current_scope().workspace_id or p.user_id != current_scope().user_id:
        raise HTTPException(403, "Portfolio authority does not match the executing workspace")
    if p.read_only or not p.at_least("operator"):
        raise HTTPException(403, "Portfolio imports require writable Operator or Admin access")
    if p.scopes and "console:manage_connectors" not in p.scopes:
        raise HTTPException(403, "Portfolio imports require console:manage_connectors")


def latest_snapshot(db, fund_id: str, effective_at: datetime | None = None, knowledge_cutoff: datetime | None = None):
    at, cutoff = effective_at or now(), knowledge_cutoff or now()
    return db.scalar(select(PortfolioSnapshot).where(
        PortfolioSnapshot.fund_id == fund_id, PortfolioSnapshot.effective_at <= at,
        PortfolioSnapshot.recorded_at <= cutoff,
    ).order_by(PortfolioSnapshot.effective_at.desc(), PortfolioSnapshot.recorded_at.desc(), PortfolioSnapshot.id.desc()).limit(1))


def snapshot_positions(db, snapshot):
    return list(db.scalars(select(PortfolioPosition).where(PortfolioPosition.snapshot_id == snapshot.id)
                           .order_by(PortfolioPosition.weight.desc(), PortfolioPosition.instrument_id)))


def _decimal(value, name):
    if value is None or not value.strip():
        return None
    try:
        number = Decimal(value.strip())
    except InvalidOperation as exc:
        raise ValueError(f"{name} must be a decimal without separators or currency symbols") from exc
    if not number.is_finite() or abs(number) >= Decimal("1e18") or number.as_tuple().exponent < -12:
        raise ValueError(f"{name} must be finite, below 10^18, with at most 12 decimal places")
    return number


def _resolve_instrument(db, instrument_id, ticker, *, identities=None, tickers=None):
    if instrument_id:
        node = identities.get(instrument_id) if identities is not None else db.get(Node, instrument_id)
        if node is None or node.kind != "instrument" or node.redirect_to:
            raise ValueError("instrument_id does not identify an active instrument in this workspace")
        if ticker and (node.attrs.get('ticker') or '').upper() != ticker.upper():
            raise ValueError("Provided instrument ID and ticker disagree; reconcile the identity in Directory")
        return node
    if not ticker:
        raise ValueError("Provide a stable instrument_id or an unambiguous known ticker")
    matches = tickers.get(ticker.upper(), []) if tickers is not None else list(db.scalars(select(Node).where(
        Node.kind == "instrument", Node.redirect_to.is_(None),
        func.upper(Node.attrs["ticker"].astext) == ticker.upper())))
    if len(matches) != 1:
        raise ValueError("Ticker is unknown or ambiguous; resolve it in Directory and provide instrument_id")
    return matches[0]


def validate_csv(db, body: PortfolioImportRequest, *, checkpoint=None) -> ImportValidation:
    errors, warnings, positions, seen = [], [], [], set()
    sample_inputs = body.sample
    mapping = body.mapping
    if set(mapping) - FIELDS:
        raise HTTPException(422, "Mapping keys must be supported position fields")
    reader = csv.DictReader(io.StringIO(body.csv_text.lstrip("\ufeff")), strict=True)
    try:
        headers = [header.strip() for header in (reader.fieldnames or [])]
        reader.fieldnames = headers
        if not headers or len(headers) != len(set(headers)) or any(not h for h in headers):
            raise ValueError("CSV must have distinct nonempty column headers")
        if len(headers) > 50:
            raise ValueError("CSV contains too many columns")
        def column(field):
            return mapping.get(field, field)
        if column("weight") not in headers and not (column("market_value") in headers and body.nav):
            raise ValueError("CSV requires weight, or market_value with a declared NAV")
        if not any(column(key) in headers for key in ("instrument_id", "ticker")):
            raise ValueError("CSV requires instrument_id or ticker")
        if any(header not in headers for header in mapping.values()):
            raise ValueError("A mapped column is absent from the CSV header")
        parsed = list(islice(reader, MAX_ROWS + 1))
        if len(parsed) > MAX_ROWS:
            errors.append(ImportIssue(code="row_limit", message=f"At most {MAX_ROWS} positions are supported"))
            parsed = parsed[:MAX_ROWS]
        identifiers = {(raw.get(column('instrument_id')) or '').strip() for raw in parsed}
        ticker_names = {(raw.get(column('ticker')) or '').strip().upper() for raw in parsed}
        nodes = db.scalars(select(Node).where(Node.kind == 'instrument', Node.redirect_to.is_(None),
            or_(Node.id.in_(identifiers - {''}), func.upper(Node.attrs['ticker'].astext).in_(ticker_names - {''}))))
        identities, tickers = {}, {}
        for node in nodes:
            identities[node.id] = node
            if node.attrs.get('ticker'):
                tickers.setdefault(node.attrs['ticker'].upper(), []).append(node)
        for index, raw in enumerate(parsed, start=2):
            if checkpoint and (index - 2) % 200 == 0:
                checkpoint(index - 2, len(parsed), len(errors), len(warnings))
            try:
                if None in raw or any(v is None for v in raw.values()):
                    raise ValueError("CSV row does not match the header column count")
                def value(key, raw=raw):
                    return (raw.get(column(key)) or "").strip()
                instrument = _resolve_instrument(db, value("instrument_id"), value("ticker"), identities=identities, tickers=tickers)
                sample_inputs = sample_inputs or bool(instrument.attrs.get('sample'))
                if instrument.id in seen:
                    raise ValueError("Duplicate instrument; aggregate position lots before import")
                with localcontext() as context:
                    context.prec = 70
                    currency = value("currency") or instrument.attrs.get("currency") or body.base_currency
                    quantity = _decimal(value("quantity"), "quantity")
                    market_value = _decimal(value("market_value"), "market_value")
                    weight = _decimal(value("weight"), "weight")
                    if weight is not None and body.weight_basis == "percent":
                        weight /= 100
                    if weight is None:
                        if market_value is None or not body.nav:
                            raise ValueError("Every row requires a weight or market value with NAV")
                        if currency != body.base_currency:
                            raise ValueError("Foreign-currency market values require an explicit NAV weight")
                        derived = market_value / body.nav
                        if abs(derived) > 10:
                            raise ValueError("Derived weight exceeds the supported 1000% gross exposure per instrument")
                        weight = derived.quantize(Decimal("0.000000000001"))
                    if body.exposure_basis == "long_only" and weight < 0:
                        raise ValueError("Negative weights require the long/short exposure basis")
                    if abs(weight) > 10:
                        raise ValueError("Position weight exceeds the supported 1000% gross exposure per instrument")
                    if quantity is not None and quantity * weight < 0:
                        raise ValueError("Quantity sign conflicts with position weight")
                    if market_value is not None and market_value * weight < 0:
                        raise ValueError("Market value sign conflicts with position weight")
                    if market_value is not None and body.nav and currency == body.base_currency:
                        if abs(market_value / body.nav - weight) > TOLERANCE:
                            raise ValueError("Weight does not reconcile with market value / NAV")
                    position = ImportedPosition(
                        instrument_id=instrument.id, name=instrument.name,
                        ticker=instrument.attrs.get("ticker"),
                        asset_class=value("asset_class") or instrument.attrs.get("asset_class") or "unspecified",
                        currency=currency, quantity=quantity, market_value=market_value, weight=weight)
                    positions.append(position)
                    seen.add(instrument.id)
                    if position.asset_class == "unspecified":
                        warnings.append(ImportIssue(row=index, code="asset_class_unknown", message="Instrument asset class is not configured"))
            except ValueError as exc:
                errors.append(ImportIssue(row=index, code="invalid_position", message=str(exc)))
    except (csv.Error, ValueError) as exc:
        errors.append(ImportIssue(code="invalid_csv", message=str(exc)))
    net = sum((p.weight for p in positions), Decimal(0))
    gross = sum((abs(p.weight) for p in positions), Decimal(0))
    if not positions and not errors:
        errors.append(ImportIssue(code="empty_import", message="Include at least one position, including cash when relevant"))
    if body.scope == "complete_snapshot" and abs(net - 1) > TOLERANCE:
        errors.append(ImportIssue(code="net_weight_mismatch", message="Complete snapshot net weights must reconcile to 100%, including cash"))
    if body.scope == "partial_disclosure" and body.exposure_basis == "long_only" and net > 1 + TOLERANCE:
        errors.append(ImportIssue(code="partial_weight_exceeds_nav", message="Partial long-only weights cannot exceed 100% of NAV"))
    if body.scope == "partial_disclosure":
        warnings.append(ImportIssue(code="partial_disclosure", message="Undisclosed positions remain unknown; weights will not be normalized"))
    return ImportValidation(valid=not errors, sample_inputs=sample_inputs, method=VALIDATION_VERSION,
        errors=errors, warnings=warnings, positions=positions, net_weight=net, gross_weight=gross,
        source_provenance=body.source_provenance)


def revision(row, status=None):
    return sha256([row.id, row.request_hash, status or row.status, row.baseline_snapshot_id, row.validation])


def import_view(db, row, *, cutoff=None, details=True, page=None):
    snapshot = db.scalar(select(PortfolioSnapshot).where(PortfolioSnapshot.import_id == row.id,
                                                       PortfolioSnapshot.recorded_at <= (cutoff or now())))
    values = dict(row.validation)
    values.setdefault('sample_inputs', row.sample)
    counts = {key: len(values[key]) for key in ('positions', 'errors', 'warnings')}
    validation_page = None
    if not details:
        values.update(positions=[], errors=[], warnings=[])
    elif page is not None:
        position_offset, issue_offset, limit = page
        values.update(positions=values['positions'][position_offset:position_offset + limit],
            errors=values['errors'][issue_offset:issue_offset + limit], warnings=values['warnings'][issue_offset:issue_offset + limit])
        validation_page = {'position_offset': position_offset, 'issue_offset': issue_offset, 'limit': limit,
            'next_position_offset': position_offset + limit if position_offset + limit < counts['positions'] else None,
            'next_issue_offset': issue_offset + limit if issue_offset + limit < max(counts['errors'], counts['warnings']) else None}
    return PortfolioImportView(
        id=row.id, fund_id=row.fund_id, source_name=row.source_name, filename=row.filename,
        effective_at=row.effective_at, recorded_at=row.recorded_at, scope=row.scope,
        base_currency=row.base_currency, status="accepted" if snapshot else "staged",
        revision=revision(row, "accepted" if snapshot else "staged"), snapshot_id=snapshot.id if snapshot else None,
        validation=ImportValidation.model_validate(values), sample=row.sample, validation_counts=counts,
        details_included=details, validation_page=validation_page)


def stage(db, body: PortfolioImportRequest, principal: Principal, *, checkpoint=None):
    from services.investments.access import writer
    writer(db, principal, role="operator", permission="console:manage_connectors")
    require_importer(principal)
    require_fund(db, body.fund_id)
    # Lock the fund row so concurrent imports/acceptances have a single baseline.
    db.scalar(select(Node).where(Node.id == body.fund_id).with_for_update())
    request_hash = sha256(body.model_dump(mode="json", exclude={"idempotency_key", "filename"}))
    existing = db.scalar(select(PortfolioImport).where(PortfolioImport.idempotency_key == body.idempotency_key))
    if existing is not None:
        if existing.request_hash != request_hash:
            raise HTTPException(409, "Idempotency key was used for a different portfolio import")
        return import_view(db, existing)
    baseline = latest_snapshot(db, body.fund_id)
    existing = db.scalar(select(PortfolioImport).where(PortfolioImport.fund_id == body.fund_id,
        PortfolioImport.request_hash == request_hash,
        PortfolioImport.validation['method'].astext == VALIDATION_VERSION,
        or_(PortfolioImport.status == "accepted",
            PortfolioImport.baseline_snapshot_id == (baseline.id if baseline else None)))
        .order_by(PortfolioImport.recorded_at.desc()).limit(1))
    if existing is not None:
        return import_view(db, existing)
    validation = validate_csv(db, body, checkpoint=checkpoint)
    raw = body.csv_text.encode("utf-8")
    row = PortfolioImport(
        id=new_id("pim"), fund_id=body.fund_id, source_name=body.source_name, filename=body.filename,
        file_key=blobs.put_bytes(raw, "csv", prefix=f"workspaces/{sha256(principal.workspace_id)[:24]}/portfolio"),
        checksum=sha256(body.csv_text), request_hash=request_hash, idempotency_key=body.idempotency_key,
        effective_at=body.effective_at, recorded_at=now(), scope=body.scope,
        base_currency=body.base_currency, nav=body.nav, exposure_basis=body.exposure_basis,
        mapping=body.mapping, validation=validation.model_dump(mode="json"), sample=validation.sample_inputs,
        status="staged", created_by=principal.user_id, baseline_snapshot_id=baseline.id if baseline else None)
    db.add(row)
    db.flush()
    return import_view(db, row)


def _accepted_response(db, snapshot, compact):
    if compact:
        from services.investments.reviews import json_value
        from services.portfolio.read_models import header, statistics
        return json_value(header(snapshot, statistics(db, [snapshot.id]), now()))
    return snapshot_view(db, snapshot)


def accept(db, import_id, expected_revision, principal, *, compact=False):
    from services.investments.access import writer
    writer(db, principal, role="operator", permission="console:manage_connectors")
    require_importer(principal)
    row = db.get(PortfolioImport, import_id)
    if row is None:
        raise HTTPException(404, "Portfolio import not found")
    fund = db.scalar(select(Node).where(Node.id == row.fund_id).with_for_update())
    if fund is None or fund.kind != "fund" or fund.redirect_to:
        raise HTTPException(404, "Fund not found")
    db.refresh(row)
    if row.status == "accepted":
        return _accepted_response(db, db.scalar(select(PortfolioSnapshot).where(PortfolioSnapshot.import_id == row.id)), compact)
    if revision(row) != expected_revision:
        raise HTTPException(409, "Import preview changed; reload before accepting")
    validation = ImportValidation.model_validate(row.validation)
    if validation.method != VALIDATION_VERSION:
        raise HTTPException(409, 'Reconciliation rules changed or their version was not retained; stage a fresh preview')
    if not validation.valid:
        raise HTTPException(422, "Resolve validation errors and stage a corrected file")
    current = latest_snapshot(db, row.fund_id)
    if (current.id if current else None) != row.baseline_snapshot_id:
        raise HTTPException(409, "A newer snapshot was accepted after this preview; stage the import again")
    if current and current.source_name != row.source_name:
        raise HTTPException(409, "This fund has a different authoritative source; reconcile sources before importing")
    identities = {node.id: node for node in db.scalars(select(Node).where(
        Node.id.in_([position.instrument_id for position in validation.positions])).order_by(Node.id).with_for_update(read=True))}
    for p in validation.positions:
        node = identities.get(p.instrument_id)
        if node is None or node.kind != "instrument" or node.redirect_to:
            raise HTTPException(409, "An instrument identity changed; stage a fresh preview")
        if node.attrs.get('sample') and not row.sample:
            raise HTTPException(409, "Directory sample qualification changed or was not retained; stage a fresh preview")
    accepted_at = now()
    snap = PortfolioSnapshot(id=new_id("psn"), fund_id=row.fund_id, import_id=row.id,
        source_name=row.source_name, scope=row.scope, effective_at=row.effective_at, recorded_at=accepted_at,
        base_currency=row.base_currency, nav=row.nav, exposure_basis=row.exposure_basis,
        sample=row.sample, accepted_by=principal.user_id, input_hash=row.request_hash)
    db.add(snap)
    db.flush()
    for p in validation.positions:
        db.add(PortfolioPosition(id=new_id("pps"), snapshot_id=snap.id, **p.model_dump()))
    db.flush()
    _project_graph(db, snap, validation.positions, principal)
    row.status = "accepted"
    db.flush()
    writer(db, principal, role='operator', permission='console:manage_connectors')
    from services.investments.events import emit
    emit(db, "portfolio.snapshot_accepted", snap, owner_id=principal.user_id, visibility="workspace")
    return _accepted_response(db, snap, compact)


def _project_graph(db, snap, positions, principal):
    from db.kg_models import Edge
    from services.kg import register
    # Supersede knowledge rather than erase old facts. A partial disclosure never
    # closes an undisclosed instrument. Out-of-order imports stay available as
    # immutable snapshots but do not roll back the live compatibility projection.
    newer = db.scalar(select(PortfolioSnapshot.id).where(
        PortfolioSnapshot.fund_id == snap.fund_id, PortfolioSnapshot.effective_at > snap.effective_at).limit(1))
    if newer:
        return
    disclosed = {p.instrument_id for p in positions}
    edges = db.scalars(select(Edge).where(Edge.src == snap.fund_id, Edge.kind == "holds", Edge.superseded_at.is_(None)))
    for edge in edges:
        if snap.scope == "complete_snapshot" or edge.dst in disclosed:
            edge.superseded_at = snap.recorded_at
    # The fund is locked and every canonical instrument was share-locked during
    # acceptance. Batch the compatibility projection without resolving each
    # identity and flushing once per position. Snapshot inputs remain exact.
    db.add_all([Edge(id=new_id('edge'), src=snap.fund_id, dst=p.instrument_id, kind='holds',
            attrs={"weight": float(p.weight), "name": p.name, "asset_class": p.asset_class,
                   "source": snap.source_name, "holdings_as_of": snap.effective_at.date().isoformat(),
                   "estimate": False, "snapshot_id": snap.id, "sample": snap.sample},
            valid_from=snap.effective_at, recorded_at=snap.recorded_at) for p in positions])
    db.flush()
    register.log(db, action="portfolio_snapshot_accepted", args={"snapshot_id": snap.id, "fund_id": snap.fund_id,
        "scope": snap.scope, "input_hash": snap.input_hash}, actor=principal.actor,
        rationale="Accepted reconciled portfolio snapshot", valid_from=snap.effective_at, recorded_at=snap.recorded_at)


def snapshot_view(db, snap, *, knowledge_cutoff=None):
    rows = snapshot_positions(db, snap)
    positions = [ImportedPosition.model_validate({key: getattr(row, key) for key in ImportedPosition.model_fields}) for row in rows]
    net = sum((p.weight for p in positions), Decimal(0))
    gross = sum((abs(p.weight) for p in positions), Decimal(0))
    coverage = snapshot_coverage(snap, net, gross, knowledge_cutoff or now())
    return PortfolioSnapshotView(id=snap.id, fund_id=snap.fund_id, source_name=snap.source_name,
        effective_at=snap.effective_at, recorded_at=snap.recorded_at, base_currency=snap.base_currency,
        nav=snap.nav, exposure_basis=snap.exposure_basis, import_id=snap.import_id, positions=positions, coverage=coverage,
        source_provenance=provenance(db, snap))


def provenance(db, snapshot):
    """Disclosure metadata is retained with the immutable import, never guessed from an effective date."""
    row = db.get(PortfolioImport, snapshot.import_id) if snapshot else None
    return dict((row.validation or {}).get("source_provenance") or {}) if row else {}


def snapshot_coverage(snap, net, gross, cutoff):
    limitations = []
    if snap.scope == "partial_disclosure":
        limitations.append("Partial disclosure; undisclosed holdings are unknown and weights are not normalized")
    if snap.sample:
        limitations.append("Contains sample portfolio inputs")
    # A stored price is not necessarily a verified compatible valuation: keep
    # price coverage unknown until the price/FX/corporate-action adapter qualifies it.
    limitations.append("Price and FX coverage has not been reconciled for this snapshot")
    stale = cutoff - snap.effective_at > timedelta(days=7)
    if stale:
        limitations.append("Holdings are more than seven days old")
    long_only = snap.exposure_basis == "long_only"
    return Coverage(holdings_scope=snap.scope, known_weight_fraction=net if long_only else None,
        undisclosed_weight_fraction=max(Decimal(0), 1 - net) if long_only else None,
        gross_exposure=gross, net_exposure=net, sample_inputs=snap.sample,
        freshness_status="stale" if stale else "current", limitations=limitations)


def context(db, fund_id, principal, *, effective_at=None, knowledge_cutoff=None, historical=False, include_imports=True):
    require_fund(db, fund_id)
    cutoff = knowledge_cutoff or now()
    snap = latest_snapshot(db, fund_id, effective_at, cutoff)
    view = snapshot_view(db, snap, knowledge_cutoff=cutoff) if snap else None
    can_import = principal.at_least("operator") and not principal.read_only and (
        not principal.scopes or "console:manage_connectors" in principal.scopes)
    imports = []
    if can_import and not historical and include_imports:
        rows = db.scalars(select(PortfolioImport).where(PortfolioImport.fund_id == fund_id,
            PortfolioImport.recorded_at <= cutoff).order_by(PortfolioImport.recorded_at.desc()).limit(25))
        imports = [import_view(db, row, cutoff=cutoff) for row in rows]
    return PortfolioContextView(fund_id=fund_id, knowledge_cutoff=cutoff, snapshot=view,
        coverage=view.coverage if view else Coverage(holdings_scope="legacy_unreconciled",
            limitations=["No accepted reconciled snapshot; existing holdings may be partial, stale, or sample data"]),
        imports=imports, can_import=can_import and not historical)
