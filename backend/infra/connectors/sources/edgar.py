"""SEC EDGAR: new filings per company and full-text search hits.

SEC fair-access rules require a declared ``User-Agent`` (company + contact
email) on every request and at most 10 requests per second.

Streams:

* ``filings``    ``data.sec.gov/submissions/CIK##########.json`` per CIK; the
  ``filings.recent`` column arrays are zipped into rows and filtered by form
  type. Cursor per CIK: last filing date + accessions seen on that date.
* ``full_text``  ``efts.sec.gov/LATEST/search-index`` (EDGAR full-text search)
  per query over ``[last date, today]``. Cursor per query.

* ``thirteenf``  13F-HR / 13F-HR/A per filer CIK (``config.thirteenf_ciks``, else ``ciks``): the filing index
  (``index.json``) is read to find the information-table XML, which is parsed into holdings rows. One item per
  filing (kind ``holding_13f``) carrying the rows in ``meta.holdings``; ``available_at`` = the FILING date, so a
  replay sees a 13F only from the day it was filed (Q2 2020–Q4 2024 BIT filings were all filed on 2025-02-12).
  The funds13f pack step ``funds13f.ingest`` stores the rows in ``holdings_13f``.

Both search streams use the accession number as ``external_id``, so a filing found
by a full-text query and by its CIK lands on the same item.

Backfill: ``filings.recent`` holds the latest ~1000 filings (at least a year);
older history lives in ``filings.files`` and is not read here.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta
from hashlib import sha256
from typing import Any

from infra.connectors.base import (
    Category,
    ChangeBatch,
    ConnectorError,
    ConnectorSpec,
    ErrorClass,
    Item,
    RateLimit,
    RawRecord,
    SourceConnector,
    StreamSpec,
    as_list,
    parse_datetime,
)
from infra.connectors.registry import register

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
FULL_TEXT_URL = "https://efts.sec.gov/LATEST/search-index"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"
DEFAULT_FORMS = ["S-1", "S-1/A", "8-K", "10-Q", "10-K", "424B4"]
THIRTEENF_FORMS = {"13F-HR", "13F-HR/A"}
INDEX_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/index.json"
SEEN_LIMIT = 300
FULL_TEXT_PAGE = 100


def parse_cik(value: Any) -> tuple[int, str | None]:
    """``"NVDA:1045810"`` -> (1045810, "NVDA"); ``"0000320193"`` -> (320193, None)."""
    text = str(value).strip()
    ticker = None
    if ":" in text:
        ticker, text = (p.strip() for p in text.split(":", 1))
        ticker = ticker.upper() or None
    try:
        return int(text.upper().removeprefix("CIK")), ticker
    except ValueError as exc:
        raise ConnectorError(f"Invalid CIK '{value}'", ErrorClass.INVALID) from exc


def _column(recent: dict[str, Any], name: str, i: int) -> Any:
    values = recent.get(name) or []
    return values[i] if i < len(values) else None


def parse_infotable(xml: bytes) -> list[dict[str, Any]]:
    """13F information table → rows {issuer, cusip, title_of_class, value_usd, shares, share_type, put_call,
    discretion}. ``value`` is reported in whole dollars since 2023 (thousands before); the raw figure is kept."""
    from lxml import etree

    root = etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    out = []
    for it in root.iter():
        if not (isinstance(it.tag, str) and it.tag.endswith("infoTable")):
            continue

        def get(name: str, node: Any = it) -> str | None:
            return next((c.text.strip() for c in node.iter() if isinstance(c.tag, str) and c.tag.endswith(name)
                         and c.text), None)

        out.append({"issuer": get("nameOfIssuer"), "cusip": (get("cusip") or "").upper(),
                    "title_of_class": get("titleOfClass"), "value_usd": float(get("value") or 0),
                    "shares": float(get("sshPrnamt") or 0), "share_type": get("sshPrnamtType"),
                    "put_call": get("putCall"), "discretion": get("investmentDiscretion")})
    return out


def document_url(cik: int, accession: str, document: str | None) -> str:
    acc = accession.replace("-", "")
    if not document:
        return f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{accession}-index.htm"
    return ARCHIVE_URL.format(cik=cik, acc=acc, doc=document)


PERIODIC_FORMS = {"10-K", "10-Q", "20-F", "40-F"}


def _form_priority(form: str | None) -> int:
    form = (form or "").upper()
    if form.startswith("424B") or form in {"S-1", "S-1/A", "S-3", "S-3ASR", "F-3"}:
        return 1
    if form in {"8-K", "8-K/A", "6-K"}:
        return 2
    return 3


DEFAULT_EXHIBIT_TYPES = ["EX-99", "EX-10", "EX-4", "EX-1"]
_INDEX_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_INDEX_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)


def parse_filing_index(html: str | bytes) -> list[dict[str, str]]:
    """Rows of an EDGAR ``{accession}-index.htm`` document table: seq, description, document, type."""
    text = html.decode("utf-8", errors="replace") if isinstance(html, bytes) else html
    rows = []
    for row in _INDEX_ROW.findall(text):
        cells = [re.sub(r"<[^>]+>", "", c).replace("&nbsp;", " ").strip() for c in _INDEX_CELL.findall(row)]
        if len(cells) < 4 or not cells[2]:
            continue
        rows.append({"seq": cells[0], "description": cells[1], "document": cells[2].split()[0], "type": cells[3].upper()})
    return rows


def select_exhibits(rows: list[dict[str, str]], types: list[str], limit: int) -> list[dict[str, str]]:
    """Exhibits whose SEC type starts with one of ``types`` (EX-99 matches EX-99.1), HTML/text only, in filing order.

    Rule-based on purpose: SEC exhibit types are a stable taxonomy (EX-99 press releases, EX-10 material contracts,
    EX-4 instruments such as indentures, EX-1 underwriting agreements), so no model is needed to choose them."""
    wanted = [t.upper() for t in types]
    out = []
    for row in rows:
        if not any(row["type"] == t or row["type"].startswith(t + ".") for t in wanted):
            continue
        if not re.fullmatch(r"[A-Za-z0-9_.-]+\.(htm|html|txt)", row["document"]):
            continue
        out.append(row)
        if len(out) >= limit:
            break
    return out


def extract_filing_text(html: str | bytes) -> str:
    """Keep visible filing text, excluding inline-XBRL contexts and hidden facts."""
    import lxml.html

    from infra.connectors.sources.page_diff import extract_text

    root = lxml.html.fromstring(html.encode('utf-8') if isinstance(html, str) else html)
    for node in list(root.iterdescendants()):
        if not isinstance(node.tag, str):
            continue
        tag = str(node.tag).lower()
        style = re.sub(r'\s+', '', node.get('style') or '').lower()
        if (tag in ('ix:header', 'ix:hidden') or node.get('hidden') is not None
                or 'display:none' in style or 'visibility:hidden' in style):
            if node.getparent() is not None:
                node.drop_tree()
    return extract_text(lxml.html.tostring(root, encoding='unicode'))


@register
class EdgarConnector(SourceConnector):
    spec = ConnectorSpec(
        type="edgar",
        name="SEC EDGAR",
        category=Category.SOURCE,
        description="New SEC filings (S-1, 8-K, 10-Q...) for tracked companies, plus EDGAR full-text search.",
        config_schema={
            "type": "object",
            "required": ["user_agent"],
            "properties": {
                "user_agent": {
                    "type": "string",
                    "title": "User-Agent",
                    "description": "Required by the SEC: company name and contact email, e.g. \"Acme Research admin@acme.com\".",
                    "default": "",
                },
                "ciks": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Companies (CIK)",
                    "description": "CIK numbers, or TICKER:CIK (e.g. NVDA:1045810).",
                    "default": [],
                },
                "form_types": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Form types",
                    "description": "Only these forms are ingested; empty means all forms.",
                    "default": DEFAULT_FORMS,
                },
                "full_text_queries": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Full-text queries",
                    "description": "Optional EDGAR full-text search phrases (matched as exact phrases), e.g. \"large language model\".",
                    "default": [],
                },
                "thirteenf_ciks": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "13F filers (CIK)",
                    "description": "Fund CIKs whose 13F-HR information tables are read (stream thirteenf); defaults to ciks.",
                    "default": [],
                },
                "lookback_days": {
                    "type": "integer",
                    "title": "Initial lookback (days)",
                    "description": "On the first run, how far back to read when no backfill window is set.",
                    "default": 30,
                    "minimum": 1,
                },
                "fetch_documents": {
                    "type": "boolean", "title": "Retain primary filing documents",
                    "description": "Fetch primary document bodies for newly discovered filings; otherwise retain metadata only.",
                    "default": False,
                },
                "documents": {
                    "type": "array", "title": "Selected SEC documents and exhibits", "default": [], "maxItems": 20,
                    "items": {"type": "object", "required": ["cik", "accession", "document"], "properties": {
                        "cik": {"type": "integer", "minimum": 1},
                        "accession": {"type": "string", "pattern": "^[0-9]{10}-[0-9]{2}-[0-9]{6}$"},
                        "document": {"type": "string", "pattern": "^[A-Za-z0-9_-]+\\.html?$"},
                        "company": {"type": "string"}, "filed_at": {"type": "string"},
                    }},
                },
                "max_documents_per_run": {
                    "type": "integer", "title": "Maximum document bodies per run",
                    "description": "Additional new filings beyond this limit remain metadata-only; narrow the issuer/form selection for full coverage. Exhibits count toward this limit.",
                    "minimum": 1, "maximum": 60, "default": 3,
                },
                "fetch_exhibits": {
                    "type": "boolean", "title": "Retain exhibits of retrieved filings",
                    "description": "Read each retrieved filing's index and retain selected exhibits (press releases, material contracts, indentures). 8-K bodies are often shells; the substance is in EX-99/EX-10/EX-4.",
                    "default": False,
                },
                "exhibit_types": {
                    "type": "array", "items": {"type": "string"}, "title": "Exhibit types",
                    "description": "SEC exhibit type prefixes; EX-99 matches EX-99.1.", "default": DEFAULT_EXHIBIT_TYPES,
                },
                "max_exhibits_per_filing": {
                    "type": "integer", "title": "Maximum exhibits per filing", "minimum": 1, "maximum": 10, "default": 3,
                },
            },
        },
        streams=(
            StreamSpec(name='documents', description='Selected primary filing documents and exhibits', item_kind='filing'),
            StreamSpec(name="filings", description="Filings per company (submissions API)", cursor_field="filing_date", item_kind="filing"),
            StreamSpec(name="full_text", description="EDGAR full-text search hits", cursor_field="file_date", item_kind="filing"),
            StreamSpec(name="thirteenf", description="13F-HR information tables per filer (holdings by filing date)",
                       cursor_field="filing_date", item_kind="holding_13f"),
        ),
        cursor="timestamp",
        default_cron="0 7 * * *",
        rate_limit=RateLimit(10, 1, "C", "SEC fair access: max 10 requests/second, declared User-Agent required"),
        docs_url="https://www.sec.gov/search-filings/edgar-application-programming-interfaces",
        status="stable",
        supports_backfill=True,
        icon="landmark",
    )

    def _headers(self) -> dict[str, str]:
        ua = (self.config.get("user_agent") or "").strip()
        if not ua:
            raise ConnectorError("SEC EDGAR requires a User-Agent with a contact email", ErrorClass.INVALID)
        return {"User-Agent": ua, "Accept": "application/json"}

    def _forms(self) -> set[str]:
        forms = self.config.get("form_types")
        return {f.strip().upper() for f in (DEFAULT_FORMS if forms is None else as_list(forms))}

    def _start_date(self, since: datetime | None, last: str | None) -> date:
        if since:
            return since.date()
        if last:
            return date.fromisoformat(last)
        days = self.ctx.backfill_days or int(self.config.get("lookback_days") or 30)
        return (self.ctx.now - timedelta(days=days)).date()

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        configured = {"documents": self.config.get("documents"), "filings": self.config.get("ciks"),
                      "full_text": self.config.get("full_text_queries"),
                      "thirteenf": self.config.get("thirteenf_ciks") or (self.config.get("ciks") if self.config.get("thirteenf") else None)}
        if self.ctx.historical_scope and stream in configured and not configured[stream]:
            yield ChangeBatch(records=[], cursor=cursor, stats={"not_applicable": True})
            return
        if stream == 'documents':
            async for batch in self._documents(stream, cursor):
                yield batch
        elif stream == "filings":
            async for batch in self._filings(stream, since, cursor):
                yield batch
        elif stream == "full_text":
            async for batch in self._full_text(stream, since, cursor):
                yield batch
        elif stream == "thirteenf":
            async for batch in self._thirteenf(stream, since, cursor):
                yield batch
        else:
            raise ConnectorError(f"Unknown stream '{stream}'", ErrorClass.INVALID)

    async def _documents(self, stream: str, cursor: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        state = dict(cursor.get('documents') or {})
        headers = {**self._headers(), 'Accept': 'text/html,application/xhtml+xml'}
        for selection in list(self.config.get('documents') or [])[:min(self.ctx.max_records or 20, 20)]:
            cik, _ = parse_cik(selection['cik'])
            accession, document = selection['accession'], selection['document']
            if not re.fullmatch(r'[0-9]{10}-[0-9]{2}-[0-9]{6}', accession) or not re.fullmatch(r'[A-Za-z0-9_-]+\.html?', document):
                raise ConnectorError('Invalid SEC document selection', ErrorClass.INVALID)
            key = accession + ':' + document
            previous = state.get(key) or {}
            url = document_url(cik, accession, document)
            response = await self.ctx.http.get(url, headers=headers, etag=previous.get('etag'), last_modified=previous.get('last_modified'))
            if response.not_modified:
                continue
            fingerprint = sha256(response.content).hexdigest()
            if fingerprint == previous.get('sha256'):
                continue
            body = extract_filing_text(response.content)
            if not body.strip():
                raise ConnectorError('Selected SEC document has no extractable text', ErrorClass.PERMANENT)
            payload = {'cik': cik, 'company': selection.get('company'), 'form': 'exhibit',
                'accession': accession, 'description': document, 'primary_document': document, 'url': url,
                'filing_date': selection.get('filed_at'), 'document_status': 'retrieved',
                'text': body, 'html': response.content.decode('utf-8', errors='replace'),
                'document_sha256': fingerprint, 'document_retrieved_at': self.ctx.now.isoformat()}
            state[key] = {'sha256': fingerprint, 'etag': response.etag, 'last_modified': response.last_modified}
            yield ChangeBatch(records=[RawRecord(stream=stream, external_id=key, payload=payload)], cursor={'documents': dict(state)})

    # -- filings ----------------------------------------------------------
    async def _filings(self, stream: str, since: datetime | None, cursor: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        headers = self._headers()
        forms = self._forms()
        state: dict[str, Any] = {k: dict(v) for k, v in (cursor.get("ciks") or {}).items()}
        documents = 0
        for raw in as_list(self.config.get("ciks")):
            cik, ticker = parse_cik(raw)
            key = str(cik)
            cstate = state.get(key) or {}
            res = await self.ctx.http.get(
                SUBMISSIONS_URL.format(cik=cik),
                headers=headers,
                etag=cstate.get("etag"),
                last_modified=cstate.get("last_modified"),
            )
            if res.not_modified:
                continue
            data = res.json() or {}
            start = self._start_date(since, cstate.get("last_filing_date"))
            seen = set(cstate.get("seen") or [])
            recent = ((data.get("filings") or {}).get("recent")) or {}
            cols = ("accessionNumber", "filingDate", "form", "primaryDocument", "primaryDocDescription", "reportDate", "acceptanceDateTime")
            n = len(recent.get("accessionNumber") or [])
            company = data.get("name")
            tickers = data.get("tickers") or ([ticker] if ticker else [])
            records: list[RawRecord] = []
            last = cstate.get("last_filing_date")
            for i in range(n):
                row = {c: _column(recent, c, i) for c in cols}
                acc, filed, form = row["accessionNumber"], row["filingDate"], (row["form"] or "").upper()
                if not acc or not filed:
                    continue
                if date.fromisoformat(filed) < start or acc in seen:
                    continue
                if forms and form not in forms:
                    continue
                seen.add(acc)
                if last is None or filed > last:
                    last = filed
                records.append(
                    RawRecord(
                        stream=stream,
                        external_id=acc,
                        payload={
                            "cik": cik,
                            "company": company,
                            "tickers": tickers,
                            "sic": data.get("sic"),
                            "sic_description": data.get("sicDescription"),
                            "accession": acc,
                            "form": row["form"],
                            "filing_date": filed,
                            "report_date": row["reportDate"] or None,
                            "accepted_at": row["acceptanceDateTime"],
                            "primary_document": row["primaryDocument"] or None,
                            "description": row["primaryDocDescription"] or None,
                            "url": document_url(cik, acc, row["primaryDocument"]),
                        },
                    )
                )
            exhibit_records: list[RawRecord] = []
            for record in records:
                record.payload['document_status'] = 'metadata_only'
            # When the document budget is short, spend it on the latest periodic report and prospectuses first,
            # then current reports newest first (records are already newest first; sort is stable).
            latest_periodic: set[str] = set()
            for record in records:
                form_key = (record.payload.get('form') or '').upper()
                if form_key in PERIODIC_FORMS and not latest_periodic & {form_key}:
                    latest_periodic.add(form_key)
                    record.payload['_priority'] = 0
            for record in sorted(records, key=lambda r: r.payload.pop('_priority', _form_priority(r.payload.get('form')))):
                if self.config.get('fetch_documents') and documents < int(self.config.get('max_documents_per_run', 3)):
                    if not re.search(r'\.(htm|html|txt)$', record.payload['url'] or '', re.I):
                        record.payload['document_status'] = 'unsupported_format'  # PDF/XML primary documents
                        continue
                    response = await self.ctx.http.get(record.payload['url'],
                        headers={**headers, 'Accept': 'text/html,application/xhtml+xml'})
                    body = extract_filing_text(response.content)
                    if not body.strip():
                        record.payload['document_status'] = 'no_extractable_text'
                        continue
                    # The native runtime retains these raw fields in its content-addressed blob store.
                    record.payload.update(text=body, html=response.content.decode('utf-8', errors='replace'),
                        document_status='retrieved', document_sha256=sha256(response.content).hexdigest(),
                        document_retrieved_at=self.ctx.now.isoformat())
                    documents += 1
                    if self.config.get('fetch_exhibits'):
                        exhibits = await self._exhibits(record.payload, headers,
                            budget=int(self.config.get('max_documents_per_run', 3)) - documents)
                        documents += len(exhibits)
                        exhibit_records.extend(exhibits)
            records.extend(exhibit_records)
            # Newest first; the next run re-reads the watermark date, so its accessions must stay.
            keep = [r.external_id for r in records if ':' not in r.external_id] + list(cstate.get("seen") or [])
            state[key] = {
                "last_filing_date": last or cstate.get("last_filing_date") or start.isoformat(),
                "seen": list(dict.fromkeys(keep))[:SEEN_LIMIT],
                "etag": res.etag,
                "last_modified": res.last_modified,
            }
            dates = [d for d in recent.get("filingDate", []) if d]
            covers = bool(dates and min(dates) <= start.isoformat()) or not (data.get("filings") or {}).get("files")
            yield ChangeBatch(records=records, cursor={"ciks": {k: dict(v) for k, v in state.items()}},
                stats={"window_covered": covers, "coverage_limit": "Recent SEC submission index only; older archive files require separate retrieval",
                       "oldest_index_date": min(dates) if dates else None})

    async def _exhibits(self, parent: dict[str, Any], headers: dict[str, str], *, budget: int) -> list[RawRecord]:
        """Retained exhibits of one filing, selected by SEC exhibit type from the filing index."""
        if budget <= 0:
            return []
        cik, accession = parent['cik'], parent['accession']
        index = await self.ctx.http.get(document_url(cik, accession, None),
            headers={**headers, 'Accept': 'text/html,application/xhtml+xml'})
        rows = parse_filing_index(index.content)
        chosen = select_exhibits(rows, as_list(self.config.get('exhibit_types') or DEFAULT_EXHIBIT_TYPES),
                                 min(budget, int(self.config.get('max_exhibits_per_filing', 3))))
        out = []
        for row in chosen:
            url = document_url(cik, accession, row['document'])
            response = await self.ctx.http.get(url, headers={**headers, 'Accept': 'text/html,application/xhtml+xml'})
            body = extract_filing_text(response.content)
            if not body.strip():
                continue
            out.append(RawRecord(stream='filings', external_id=f"{accession}:{row['document']}", payload={
                'cik': cik, 'company': parent.get('company'), 'tickers': parent.get('tickers') or [],
                'sic': parent.get('sic'), 'sic_description': parent.get('sic_description'),
                'accession': accession, 'form': 'exhibit', 'exhibit_type': row['type'],
                'parent_form': parent.get('form'), 'description': row['description'] or row['type'],
                'filing_date': parent.get('filing_date'), 'report_date': parent.get('report_date'),
                'accepted_at': parent.get('accepted_at'), 'primary_document': row['document'], 'url': url,
                'document_status': 'retrieved', 'text': body,
                'html': response.content.decode('utf-8', errors='replace'),
                'document_sha256': sha256(response.content).hexdigest(),
                'document_retrieved_at': self.ctx.now.isoformat()}))
        return out

    # -- 13F information tables -------------------------------------------
    async def _thirteenf(self, stream: str, since: datetime | None, cursor: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        headers = self._headers()
        state: dict[str, Any] = {k: dict(v) for k, v in (cursor.get("ciks") or {}).items()}
        for raw in as_list(self.config.get("thirteenf_ciks") or self.config.get("ciks")):
            cik, _ = parse_cik(raw)
            key = str(cik)
            cstate = state.get(key) or {}
            data = (await self.ctx.http.get(SUBMISSIONS_URL.format(cik=cik), headers=headers)).json() or {}
            start = self._start_date(since, cstate.get("last_filing_date"))
            seen = set(cstate.get("seen") or [])
            recent = ((data.get("filings") or {}).get("recent")) or {}
            last = cstate.get("last_filing_date")
            records: list[RawRecord] = []
            for i in range(len(recent.get("accessionNumber") or [])):
                acc, filed = _column(recent, "accessionNumber", i), _column(recent, "filingDate", i)
                form = (_column(recent, "form", i) or "").upper()
                if not acc or not filed or form not in THIRTEENF_FORMS or acc in seen:
                    continue
                if date.fromisoformat(filed) < start:
                    continue
                xml = await self._infotable(cik, acc, headers)
                if xml is None:
                    continue
                seen.add(acc)
                if last is None or filed > last:
                    last = filed
                records.append(RawRecord(stream=stream, external_id=acc, payload={
                    "cik": cik, "company": data.get("name"), "accession": acc, "form": form, "filing_date": filed,
                    "report_date": _column(recent, "reportDate", i) or None,
                    "accepted_at": _column(recent, "acceptanceDateTime", i),
                    "url": document_url(cik, acc, None), "holdings": parse_infotable(xml)}))
            keep = [r.external_id for r in records if ':' not in r.external_id] + list(cstate.get("seen") or [])
            state[key] = {"last_filing_date": last or cstate.get("last_filing_date") or start.isoformat(),
                          "seen": list(dict.fromkeys(keep))[:SEEN_LIMIT]}
            yield ChangeBatch(records=records, cursor={"ciks": {k: dict(v) for k, v in state.items()}})

    async def _infotable(self, cik: int, accession: str, headers: dict[str, str]) -> bytes | None:
        acc = accession.replace("-", "")
        index = (await self.ctx.http.get(INDEX_URL.format(cik=cik, acc=acc), headers=headers)).json() or {}
        names = [f.get("name", "") for f in ((index.get("directory") or {}).get("item") or [])]
        xmls = [n for n in names if n.lower().endswith(".xml") and "primary_doc" not in n.lower()]
        pick = next((n for n in xmls if "info" in n.lower()), xmls[0] if xmls else None)
        if pick is None:
            return None
        res = await self.ctx.http.get(ARCHIVE_URL.format(cik=cik, acc=acc, doc=pick),
                                      headers={**headers, "Accept": "application/xml"})
        return res.content

    # -- full text --------------------------------------------------------
    async def _full_text(self, stream: str, since: datetime | None, cursor: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        headers = self._headers()
        forms = sorted(self._forms())
        today = ((self.ctx.window_end - timedelta(microseconds=1)) if self.ctx.window_end else self.ctx.now).date()
        state: dict[str, Any] = {k: dict(v) for k, v in (cursor.get("queries") or {}).items()}
        for query in as_list(self.config.get("full_text_queries")):
            qstate = state.get(query) or {}
            start = self._start_date(since, qstate.get("last_date"))
            seen = list(qstate.get("seen") or [])
            seen_set = set(seen)
            last = qstate.get("last_date")
            phrase = query if query.startswith('"') else f'"{query}"'
            offset = 0
            while True:
                params: dict[str, Any] = {
                    "q": phrase,
                    "dateRange": "custom",
                    "startdt": start.isoformat(),
                    "enddt": today.isoformat(),
                }
                if forms:
                    params["forms"] = ",".join(forms)
                if offset:
                    params["from"] = offset
                data = await self.ctx.http.get_json(FULL_TEXT_URL, params=params, headers=headers)
                hits = ((data or {}).get("hits") or {}).get("hits") or []
                total = (((data or {}).get("hits") or {}).get("total") or {}).get("value") or 0
                records: list[RawRecord] = []
                for hit in hits:
                    src = hit.get("_source") or {}
                    acc = src.get("adsh") or str(hit.get("_id", "")).split(":")[0]
                    if not acc or acc in seen_set:
                        continue
                    seen_set.add(acc)
                    seen.append(acc)
                    filed = src.get("file_date")
                    if filed and (last is None or filed > last):
                        last = filed
                    doc = str(hit.get("_id", "")).split(":", 1)[1] if ":" in str(hit.get("_id", "")) else None
                    ciks = [int(c) for c in src.get("ciks") or [] if str(c).isdigit()]
                    records.append(
                        RawRecord(
                            stream=stream,
                            external_id=acc,
                            payload={
                                "cik": ciks[0] if ciks else None,
                                "company": (src.get("display_names") or [None])[0],
                                "accession": acc,
                                "form": src.get("form") or src.get("file_type"),
                                "filing_date": filed,
                                "report_date": src.get("period_ending"),
                                "primary_document": doc,
                                "description": src.get("file_description"),
                                "url": document_url(ciks[0], acc, doc) if ciks else None,
                                "query": query,
                            },
                        )
                    )
                offset += len(hits)
                done = not hits or offset >= total or offset >= 1000
                # Advance the date watermark only once every page for this query is read.
                state[query] = {
                    "last_date": (last if done else qstate.get("last_date")) or start.isoformat(),
                    "seen": seen[-SEEN_LIMIT:],
                }
                yield ChangeBatch(records=records, cursor={"queries": {k: dict(v) for k, v in state.items()}},
                    stats={"window_covered": done and offset >= total, "result_count": total,
                           "coverage_limit": "SEC full-text results capped at 1000 per query"})
                if done:
                    break

    # -- normalize --------------------------------------------------------
    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        if record.stream == "thirteenf":
            rows = p.get("holdings") or []
            filed = p.get("filing_date")
            return [Item(
                kind="holding_13f", external_id=record.external_id,
                title=f"{p.get('company') or p.get('cik')} {p.get('form')} information table ({p.get('report_date')})",
                url=p.get("url"), text=f"{len(rows)} positions, total value {sum(r['value_usd'] for r in rows):,.0f}",
                authors=[p["company"]] if p.get("company") else [],
                published_at=parse_datetime(p.get("accepted_at")) or parse_datetime(filed),
                meta={"filer_cik": str(p.get("cik")), "cik": p.get("cik"), "company": p.get("company"),
                      "accession": p.get("accession"), "form": p.get("form"), "filing_date": filed,
                      "filed_at": filed, "available_at": filed, "period": p.get("report_date"),
                      "report_date": p.get("report_date"), "holdings": rows})]
        company = p.get("company")
        form = p.get("form")
        title = " ".join(x for x in (company, form, p.get("description")) if x) or record.external_id
        meta = {
            "cik": p.get("cik"),
            "company": company,
            "tickers": p.get("tickers") or [],
            "form": form,
            "accession": p.get("accession"),
            "filing_date": p.get("filing_date"),
            "report_date": p.get("report_date"),
            "primary_document": p.get("primary_document"),
            "document_status": p.get("document_status", "metadata_only"),
            "document_sha256": p.get("document_sha256"),
            "document_retrieved_at": p.get("document_retrieved_at"),
            "document_text_method": 'sec-visible-html/v1' if p.get('html') else None,
        }
        if p.get("exhibit_type"):
            meta["exhibit_type"] = p["exhibit_type"]
            meta["parent_form"] = p.get("parent_form")
        if p.get("query"):
            meta["matched_query"] = p["query"]
        if p.get("sic"):
            meta["sic"] = p.get("sic")
            meta["sic_description"] = p.get("sic_description")
        return [
            Item(
                kind="filing",
                external_id=record.external_id,
                title=title,
                url=p.get("url"),
                text=extract_filing_text(p['html']) if p.get('html') else p.get("text") or p.get("description"),
                authors=[company] if company else [],
                published_at=parse_datetime(p.get("accepted_at")) or parse_datetime(p.get("filing_date")),
                meta=meta,
            )
        ]
