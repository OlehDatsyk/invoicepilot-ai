"""Possible-duplicate detection. Produces warnings only - nothing is ever merged or deleted automatically.

Rules (all within one workspace, comparing against every other invoice):

* ``same_document``  - an attached file has the same SHA-256 fingerprint as a file of the other invoice.
* ``same_number``    - same supplier and the same invoice number after normalisation
                       ("INV-001" == "inv 0001").
* ``same_amount_and_date`` - same supplier, currency, total and invoice date (number missing or different).
* ``same_amount_near_date`` - same supplier, currency and total with invoice dates up to 7 days apart and
                       no conflicting invoice numbers.

Deliberately NOT flagged (false-positive guards): different suppliers with similar invoice numbers, and
recurring invoices from one supplier for the same amount more than 7 days apart (subscriptions, rent).
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.models import Document, DuplicateDismissal, Invoice

NEAR_DAYS = 7
STRENGTH = {"same_document": 3, "same_number": 3, "same_amount_and_date": 2, "same_amount_near_date": 1}
LABEL = {
    "same_document": "The same file is attached to both invoices.",
    "same_number": "Same supplier and invoice number.",
    "same_amount_and_date": "Same supplier, amount and invoice date.",
    "same_amount_near_date": "Same supplier and amount, dated within a week.",
}


def _pair(a: uuid.UUID, b: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    return (a, b) if str(a) < str(b) else (b, a)


def dismissed_ids(db: Session, invoice: Invoice) -> set[uuid.UUID]:
    rows = db.execute(
        select(DuplicateDismissal.invoice_a, DuplicateDismissal.invoice_b).where(
            DuplicateDismissal.workspace_id == invoice.workspace_id,
            or_(DuplicateDismissal.invoice_a == invoice.id, DuplicateDismissal.invoice_b == invoice.id),
        )
    ).all()
    return {b if a == invoice.id else a for a, b in rows}


def find_duplicates(db: Session, invoice: Invoice, include_dismissed: bool = False) -> list[dict[str, Any]]:
    ws = invoice.workspace_id
    matches: dict[uuid.UUID, set[str]] = {}

    def add(other_id: uuid.UUID, reason: str) -> None:
        if other_id != invoice.id:
            matches.setdefault(other_id, set()).add(reason)

    # 1. identical files
    hashes = select(Document.sha256).where(Document.workspace_id == ws, Document.invoice_id == invoice.id)
    for (other_id,) in db.execute(
        select(Document.invoice_id).where(
            Document.workspace_id == ws,
            Document.invoice_id.is_not(None),
            Document.invoice_id != invoice.id,
            Document.sha256.in_(hashes),
        )
    ).all():
        add(other_id, "same_document")

    if invoice.supplier_key:
        base = select(Invoice).where(
            Invoice.workspace_id == ws, Invoice.id != invoice.id, Invoice.supplier_key == invoice.supplier_key
        )
        conditions = []
        if invoice.invoice_number_key:
            conditions.append(Invoice.invoice_number_key == invoice.invoice_number_key)
        if invoice.total_amount is not None:
            amount_match = and_(
                Invoice.currency == invoice.currency, Invoice.total_amount == invoice.total_amount
            )
            if invoice.invoice_date is not None:
                conditions.append(
                    and_(
                        amount_match,
                        Invoice.invoice_date.between(
                            invoice.invoice_date - timedelta(days=NEAR_DAYS),
                            invoice.invoice_date + timedelta(days=NEAR_DAYS),
                        ),
                    )
                )
            else:
                conditions.append(and_(amount_match, Invoice.invoice_date.is_(None)))
        if conditions:
            for other in db.scalars(base.where(or_(*conditions)).limit(50)):
                if invoice.invoice_number_key and other.invoice_number_key == invoice.invoice_number_key:
                    add(other.id, "same_number")
                    continue
                numbers_conflict = bool(
                    invoice.invoice_number_key
                    and other.invoice_number_key
                    and other.invoice_number_key != invoice.invoice_number_key
                )
                if other.total_amount != invoice.total_amount or other.currency != invoice.currency:
                    continue
                if other.invoice_date == invoice.invoice_date:
                    if not numbers_conflict:
                        add(other.id, "same_amount_and_date")
                    elif invoice.invoice_date is not None:
                        # Different numbers but identical supplier/amount/date: still worth a look.
                        add(other.id, "same_amount_near_date")
                elif not numbers_conflict:
                    add(other.id, "same_amount_near_date")

    if not matches:
        return []
    dismissed = dismissed_ids(db, invoice)
    others = {
        i.id: i
        for i in db.scalars(select(Invoice).where(Invoice.workspace_id == ws, Invoice.id.in_(matches)))
    }
    result: list[dict[str, Any]] = []
    for other_id, reasons in matches.items():
        found = others.get(other_id)
        if found is None:
            continue
        other = found
        is_dismissed = other_id in dismissed
        if is_dismissed and not include_dismissed:
            continue
        ordered = sorted(reasons, key=lambda r: -STRENGTH[r])
        result.append(
            {
                "invoice_id": str(other.id),
                "invoice_number": other.invoice_number,
                "supplier_name": other.supplier_name,
                "invoice_date": other.invoice_date.isoformat() if other.invoice_date else None,
                "total_amount": str(other.total_amount) if other.total_amount is not None else None,
                "currency": other.currency,
                "reasons": ordered,
                "messages": [LABEL[r] for r in ordered],
                "confidence": "high"
                if STRENGTH[ordered[0]] >= 3
                else ("medium" if STRENGTH[ordered[0]] == 2 else "low"),
                "dismissed": is_dismissed,
            }
        )
    result.sort(key=lambda r: -STRENGTH[r["reasons"][0]])
    return result


def dismiss(db: Session, invoice: Invoice, other: Invoice, user_id: uuid.UUID) -> None:
    a, b = _pair(invoice.id, other.id)
    exists = db.scalar(
        select(DuplicateDismissal).where(DuplicateDismissal.invoice_a == a, DuplicateDismissal.invoice_b == b)
    )
    if exists is None:
        db.add(
            DuplicateDismissal(
                workspace_id=invoice.workspace_id, invoice_a=a, invoice_b=b, dismissed_by=user_id
            )
        )


def file_already_uploaded(db: Session, workspace_id: uuid.UUID, sha256: str) -> list[dict[str, Any]]:
    rows = db.execute(
        select(Document.id, Document.original_filename, Document.invoice_id, Document.created_at)
        .where(Document.workspace_id == workspace_id, Document.sha256 == sha256)
        .order_by(Document.created_at)
        .limit(10)
    ).all()
    return [
        {
            "document_id": str(r.id),
            "filename": r.original_filename,
            "invoice_id": str(r.invoice_id) if r.invoice_id else None,
            "uploaded_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
