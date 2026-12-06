"""Extraction pipeline: provider selection, the durable queue (documents.extraction_status), processing
and applying results to the draft invoice.

The queue lives in PostgreSQL, so queued work survives restarts. Workers claim rows with
``FOR UPDATE SKIP LOCKED``; rows stuck in ``processing`` (a crashed worker) are re-queued after
EXTRACTION_STALE_MINUTES, up to EXTRACTION_MAX_ATTEMPTS.
"""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import session_scope
from app.extraction.providers import (
    AI_PROVIDERS,
    ExtractionFailed,
    ExtractionUnavailable,
    Provider,
    get_provider,
)
from app.extraction.result import AMOUNT_FIELDS, DATE_FIELDS, FIELDS, validate_extraction
from app.models import Document, ExtractionStatus, Invoice, InvoiceLineItem, ReviewStatus, Workspace
from app.services import audit, money
from app.services.invoices import invoice_number_key, supplier_key
from app.services.redaction import redact_text
from app.services.storage import StorageError, get_storage

log = logging.getLogger(__name__)

KEY_SETTING = {"openai": "openai_api_key", "anthropic": "anthropic_api_key", "gemini": "gemini_api_key"}
PROVIDER_LABEL = {
    "openai": "OpenAI",
    "anthropic": "Anthropic Claude",
    "gemini": "Google Gemini",
    "pdf_text": "Built-in PDF text reader",
    "none": "Disabled",
}


def resolve_provider_name() -> tuple[str, str | None]:
    """Return (provider name, problem). Provider "none" means automatic extraction is unavailable."""
    s = get_settings()
    choice = s.extraction_provider
    if choice == "none":
        return "none", "Automatic extraction is turned off (EXTRACTION_PROVIDER=none)."
    if choice == "auto":
        for name in AI_PROVIDERS:
            if getattr(s, KEY_SETTING[name]):
                return name, None
        return "pdf_text", None
    if choice in AI_PROVIDERS and not getattr(s, KEY_SETTING[choice]):
        return "none", f"EXTRACTION_PROVIDER={choice} but {KEY_SETTING[choice].upper()} is not set."
    return choice, None


def provider_status() -> dict[str, Any]:
    s = get_settings()
    name, problem = resolve_provider_name()
    configured = [p for p in AI_PROVIDERS if getattr(s, KEY_SETTING[p])]
    if name == "none":
        message = (problem or "") + " Invoices can still be entered manually."
    elif name == "pdf_text":
        message = (
            "No AI provider is configured. The built-in reader can read the text of digital PDFs with simple "
            "rules; scanned PDFs and photos must be entered manually. Set ANTHROPIC_API_KEY, OPENAI_API_KEY or "
            "GEMINI_API_KEY to enable AI/OCR extraction."
        )
    else:
        message = f"AI extraction with {PROVIDER_LABEL[name]} is enabled for PDFs and images."
    return {
        "provider": name,
        "provider_label": PROVIDER_LABEL[name],
        "mode": "disabled" if name == "none" else ("local_text" if name == "pdf_text" else "ai"),
        "ai_enabled": name in AI_PROVIDERS,
        "supports_images": name in AI_PROVIDERS,
        "configured_ai_providers": configured,
        "model": {"openai": s.openai_model, "anthropic": s.anthropic_model, "gemini": s.gemini_model}.get(
            name
        ),
        "daily_ai_limit_per_workspace": s.ai_daily_extractions_per_workspace,
        "low_confidence_threshold": s.low_confidence_threshold,
        "message": message.strip(),
    }


def _provider_for(content_type: str) -> tuple[Provider | None, str]:
    name, problem = resolve_provider_name()
    if name == "none":
        return None, (
            problem or "Automatic extraction is not configured."
        ) + " Enter the invoice details manually."
    provider = get_provider(name)
    if not provider.supports(content_type):
        return None, (
            "Automatic extraction is unavailable for images: reading photos and scans needs an AI provider "
            "(set ANTHROPIC_API_KEY, OPENAI_API_KEY or GEMINI_API_KEY). Enter the invoice details manually."
        )
    return provider, ""


def queue_extraction(document: Document) -> None:
    provider, reason = _provider_for(document.content_type)
    if provider is None:
        document.extraction_status = ExtractionStatus.UNAVAILABLE.value
        document.extraction_error = reason
        document.extraction_provider = ""
        return
    document.extraction_status = ExtractionStatus.QUEUED.value
    document.extraction_provider = provider.name
    document.extraction_error = ""


# --------------------------------------------------------------------------- applying results


def _set_field(invoice: Invoice, name: str, value: Any) -> None:
    if name in DATE_FIELDS:
        value = date.fromisoformat(value) if value else None
    elif name in AMOUNT_FIELDS:
        value = Decimal(value) if value is not None else None
    setattr(invoice, name, value)


def apply_result(invoice: Invoice, result: dict[str, Any], workspace: Workspace) -> None:
    """Fill the draft with extracted values. Values a user typed or edited are never overwritten, and
    missing values stay empty."""
    sources = dict(invoice.field_sources or {})
    confidence = dict(invoice.field_confidence or {})
    fields = result["fields"]
    user_set = {k for k, v in sources.items() if v in ("manual", "edited")}

    currency_value = fields["currency"]["value"]
    if "currency" not in user_set:
        if currency_value:
            invoice.currency = currency_value
            sources["currency"], confidence["currency"] = "extracted", fields["currency"]["confidence"]
        else:
            invoice.currency = invoice.currency or workspace.default_currency
            sources["currency"] = "default"
            confidence.pop("currency", None)

    for name in FIELDS:
        if name == "currency" or name in user_set:
            continue
        item = fields[name]
        if item["value"] is None:
            if sources.get(name) == "extracted":
                sources.pop(name, None)
                confidence.pop(name, None)
            continue
        value = item["value"]
        if name in AMOUNT_FIELDS:
            amount = Decimal(value)
            if money.has_excess_precision(amount, invoice.currency):
                amount = money.quantize(amount, invoice.currency)
                item["confidence"] = min(item["confidence"] or 0.5, 0.5)
            value = str(amount)
        _set_field(invoice, name, value)
        sources[name] = "extracted"
        confidence[name] = item["confidence"]

    if "line_items" not in user_set and result["line_items"]:
        invoice.line_items.clear()
        for pos, li in enumerate(result["line_items"]):
            li_amount = Decimal(li["amount"]) if li["amount"] is not None else None
            invoice.line_items.append(
                InvoiceLineItem(
                    workspace_id=invoice.workspace_id,
                    position=pos,
                    description=li["description"],
                    quantity=Decimal(li["quantity"]) if li["quantity"] is not None else None,
                    unit_price=Decimal(li["unit_price"]) if li["unit_price"] is not None else None,
                    tax_rate=Decimal(li["tax_rate"])
                    if li["tax_rate"] is not None and abs(Decimal(li["tax_rate"])) < 1000
                    else None,
                    amount=money.quantize(li_amount, invoice.currency) if li_amount is not None else None,
                    confidence=li["confidence"],
                )
            )
        sources["line_items"] = "extracted"
        known = [li["confidence"] for li in result["line_items"] if li["confidence"] is not None]
        confidence["line_items"] = min(known) if known else None  # type: ignore[assignment]

    invoice.supplier_key = supplier_key(invoice.supplier_name)
    invoice.invoice_number_key = invoice_number_key(invoice.invoice_number)
    invoice.field_sources = sources
    invoice.field_confidence = {k: v for k, v in confidence.items() if v is not None or k in sources}
    invoice.extraction_warnings = list(result["warnings"])
    invoice.extraction_provider = result["provider"]


# --------------------------------------------------------------------------- processing


def _daily_ai_count(db: Session, workspace_id: uuid.UUID, exclude: uuid.UUID) -> int:
    since = datetime.now(UTC) - timedelta(hours=24)
    return (
        db.scalar(
            select(func.count()).where(
                Document.workspace_id == workspace_id,
                Document.id != exclude,
                Document.extraction_provider.in_(AI_PROVIDERS),
                Document.extraction_started_at >= since,
            )
        )
        or 0
    )


def process_document(db: Session, document: Document) -> None:
    """Run extraction for a claimed document (status = processing). Commits nothing; the caller does."""
    s = get_settings()
    provider, reason = _provider_for(document.content_type)
    if provider is None:
        document.extraction_status = ExtractionStatus.UNAVAILABLE.value
        document.extraction_error = reason
        return
    document.extraction_provider = provider.name
    if (
        provider.is_ai
        and _daily_ai_count(db, document.workspace_id, document.id) >= s.ai_daily_extractions_per_workspace
    ):
        document.extraction_status = ExtractionStatus.FAILED.value
        document.extraction_error = (
            f"The workspace reached its limit of {s.ai_daily_extractions_per_workspace} AI extractions in 24 hours. "
            "Try again later or enter the details manually."
        )
        return
    try:
        data = get_storage(document.storage_backend).get(db, document.id, document.storage_key)
        raw = provider.extract(data, document.content_type)
        result = validate_extraction(raw, provider.name)
    except ExtractionUnavailable as exc:
        document.extraction_status = ExtractionStatus.UNAVAILABLE.value
        document.extraction_error = str(exc)
        return
    except ExtractionFailed as exc:
        message = redact_text(str(exc))
        if exc.retryable and document.extraction_attempts < s.extraction_max_attempts:
            document.extraction_status = ExtractionStatus.QUEUED.value
            document.extraction_error = message + " (will retry)"
        else:
            document.extraction_status = ExtractionStatus.FAILED.value
            document.extraction_error = message
        return
    except StorageError as exc:
        document.extraction_status = ExtractionStatus.FAILED.value
        document.extraction_error = str(exc)
        return
    except Exception:
        log.exception("extraction crashed for document %s", document.id)
        document.extraction_status = ExtractionStatus.FAILED.value
        document.extraction_error = "Extraction failed unexpectedly. Enter the details manually or retry."
        return

    document.extraction_result = result
    document.extraction_status = ExtractionStatus.COMPLETED.value
    document.extraction_error = ""
    document.extraction_completed_at = datetime.now(UTC)
    if document.invoice_id:
        invoice = db.scalar(
            select(Invoice).where(
                Invoice.id == document.invoice_id, Invoice.workspace_id == document.workspace_id
            )
        )
        if invoice is not None and invoice.review_status == ReviewStatus.NEEDS_REVIEW.value:
            workspace = db.get(Workspace, document.workspace_id)
            assert workspace is not None
            apply_result(invoice, result, workspace)
            audit.record(
                db,
                "invoice.extracted",
                workspace_id=document.workspace_id,
                target_type="invoice",
                target_id=invoice.id,
                details={"provider": provider.name, "document_id": str(document.id)},
            )


def requeue_stale(db: Session) -> int:
    s = get_settings()
    cutoff = datetime.now(UTC) - timedelta(minutes=s.extraction_stale_minutes)
    stale = Document.extraction_status == ExtractionStatus.PROCESSING.value
    old = Document.extraction_started_at < cutoff
    failed = db.execute(
        update(Document)
        .where(stale, old, Document.extraction_attempts >= s.extraction_max_attempts)
        .values(extraction_status=ExtractionStatus.FAILED.value, extraction_error="Extraction timed out.")
    )
    requeued = db.execute(
        update(Document)
        .where(stale, old, Document.extraction_attempts < s.extraction_max_attempts)
        .values(extraction_status=ExtractionStatus.QUEUED.value)
    )
    return int(getattr(failed, "rowcount", 0) or 0) + int(getattr(requeued, "rowcount", 0) or 0)


def claim_next(db: Session) -> Document | None:
    s = get_settings()
    now = datetime.now(UTC)
    # Retryable failures go back to the queue with their claim time kept in extraction_started_at;
    # wait retry_seconds x attempts before claiming them again (rate limits, timeouts, 5xx).
    backoff = func.make_interval(0, 0, 0, 0, 0, 0, s.extraction_retry_seconds * Document.extraction_attempts)
    ready = or_(
        Document.extraction_attempts == 0,
        Document.extraction_started_at.is_(None),
        Document.extraction_started_at + backoff <= now,
    )
    doc = db.scalar(
        select(Document)
        .where(Document.extraction_status == ExtractionStatus.QUEUED.value, ready)
        .order_by(Document.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if doc is None:
        return None
    doc.extraction_status = ExtractionStatus.PROCESSING.value
    doc.extraction_started_at = datetime.now(UTC)
    doc.extraction_attempts += 1
    return doc


def run_one() -> bool:
    with session_scope() as db:
        doc = claim_next(db)
        if doc is None:
            return False
        doc_id = doc.id
    with session_scope() as db:
        doc = db.get(Document, doc_id)
        if doc is not None and doc.extraction_status == ExtractionStatus.PROCESSING.value:
            process_document(db, doc)
    return True


def run_pending(limit: int = 100) -> int:
    """Process queued documents synchronously (tests and the CLI worker)."""
    count = 0
    while count < limit and run_one():
        count += 1
    return count


class ExtractionWorker:
    """Background thread polling the queue. One per process; safe to run several processes."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="extraction-worker", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=10)

    def _loop(self) -> None:
        s = get_settings()
        last_sweep = 0.0
        while not self._stop.is_set():
            try:
                now = datetime.now(UTC).timestamp()
                if now - last_sweep > 60:
                    with session_scope() as db:
                        requeue_stale(db)
                    last_sweep = now
                if run_one():
                    continue
            except Exception:
                log.exception("extraction worker iteration failed")
            self._stop.wait(s.worker_poll_seconds)
