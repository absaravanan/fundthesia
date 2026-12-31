"""PDF text extraction for connectors (model / system cards, filings, papers).

Uses pdfminer.six, which is already installed through ``markitdown[pdf]``.
Extraction is CPU-bound, so callers run it in a thread
(``await asyncio.to_thread(extract_pdf, data)``).
"""

from __future__ import annotations

import io
import logging
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

DEFAULT_MAX_PAGES = 200
MAX_TEXT_CHARS = 2_000_000


def is_pdf(content: bytes | None, content_type: str | None = None, url: str | None = None) -> bool:
    """True when the bytes, the Content-Type or the URL path say PDF."""
    if content and content[:5] == b"%PDF-":
        return True
    if content_type and "application/pdf" in content_type.lower():
        return True
    if url and urlparse(url).path.lower().endswith(".pdf"):
        return bool(content is None or content[:5] == b"%PDF-")
    return False


def _pdf_info(data: bytes) -> dict[str, Any]:
    from pdfminer.pdfdocument import PDFDocument
    from pdfminer.pdfparser import PDFParser
    from pdfminer.pdftypes import resolve1

    out: dict[str, Any] = {}
    try:
        doc = PDFDocument(PDFParser(io.BytesIO(data)))
        for info in doc.info or []:
            for key in ("Title", "Author", "CreationDate", "ModDate"):
                value = resolve1(info.get(key)) if info.get(key) is not None else None
                if isinstance(value, bytes):
                    value = _decode_pdf_string(value)
                if value and key.lower() not in out:
                    out[key.lower()] = str(value).strip()
        pages = resolve1(doc.catalog.get("Pages")) if doc.catalog else None
        if isinstance(pages, dict) and pages.get("Count") is not None:
            out["page_count"] = int(resolve1(pages["Count"]))
    except Exception as exc:  # metadata is best effort
        logger.debug("pdf info failed: %s", exc)
    return out


def _decode_pdf_string(value: bytes) -> str:
    if value.startswith(b"\xfe\xff"):
        return value[2:].decode("utf-16-be", errors="replace")
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError:
        return value.decode("latin-1", errors="replace")


def pdf_date(value: str | None) -> str | None:
    """``D:20261028120000Z`` / ``D:20261028120000+01'00'`` -> ISO date string."""
    if not value:
        return None
    text = value[2:] if value.startswith("D:") else value
    digits = "".join(ch for ch in text[:14] if ch.isdigit())
    if len(digits) < 8:
        return None
    iso = f"{digits[0:4]}-{digits[4:6]}-{digits[6:8]}"
    if len(digits) >= 12:
        iso += f"T{digits[8:10]}:{digits[10:12]}:{digits[12:14] or '00'}+00:00"
    return iso


def extract_pdf(data: bytes, *, max_pages: int = DEFAULT_MAX_PAGES) -> dict[str, Any]:
    """Text plus metadata in the same shape as ``crawl.extract_article``."""
    from pdfminer.high_level import extract_text

    info = _pdf_info(data)
    try:
        text = extract_text(io.BytesIO(data), maxpages=max_pages or 0) or ""
    except Exception as exc:
        raise ValueError(f"PDF extraction failed: {exc}") from exc
    lines = [" ".join(line.split()) for line in text.splitlines()]
    clean = "\n".join(line for line in lines if line)[:MAX_TEXT_CHARS]
    title = info.get("title") or next((line for line in clean.splitlines() if len(line) > 3), None)
    page_count = info.get("page_count")
    return {
        "title": (title or "").strip() or None,
        "text": clean,
        "published": pdf_date(info.get("creationdate")),
        "author": info.get("author"),
        "description": None,
        "site_name": None,
        "extractor": "pdfminer",
        "page_count": page_count,
        "truncated": bool(page_count and max_pages and page_count > max_pages),
    }
