"""Invoice domain logic: normalisation, payment status, overdue calculation and review checks."""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.extraction.result import REQUIRED_FOR_CONFIRMATION
from app.models import Invoice, Payment, PaymentStatus, ReviewStatus, Workspace
from app.services import money

_SUFFIXES = re.compile(
    r"\b(ltd|limited|llc|inc|incorporated|plc|gmbh|sarl|s\.?a|bv|b\.?v|co|company|corp|corporation|llp|ug|ag|oy|ab|as|sp\s?z\s?o\s?o|tov)\b\.?"
)


def supplier_key(name: str | None) -> str:
    """Case/punctuation/legal-suffix insensitive key: "ACME Ltd." == "Acme Limited" == "acme"."""
    if not name:
        return ""
    text = unicodedata.normalize("NFKD", name)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = text.replace("&", " and ")
    text = _SUFFIXES.sub(" ", text)
    text = re.sub(r"[\W_]+", " ", text)  # any script's letters/digits survive (e.g. Cyrillic names)
    return " ".join(text.split())[:200]


def invoice_number_key(number: str | None) -> str:
    """ "INV-001", "inv 0001" and "INV001" all map to "INV1"."""
    if not number:
        return ""
    text = re.sub(r"[^0-9A-Za-z]", "", number).upper()
    text = re.sub(r"\d+", lambda m: str(int(m.group(0))), text)
    return text[:100]


def workspace_today(workspace: Workspace) -> date:
    try:
        tz = ZoneInfo(workspace.timezone or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("UTC")
    return datetime.now(UTC).astimezone(tz).date()


def outstanding(invoice: Invoice) -> Decimal | None:
    if invoice.total_amount is None:
        return None
    return money.quantize(invoice.total_amount - (invoice.amount_paid or Decimal(0)), invoice.currency)


def effective_status(invoice: Invoice, today: date) -> str:
    """pending_review | paid | partially_paid | overdue | unpaid"""
    if invoice.review_status == ReviewStatus.NEEDS_REVIEW.value:
        return "pending_review"
    if invoice.payment_status == PaymentStatus.PAID.value:
        return "paid"
    if invoice.due_date is not None and invoice.due_date < today:
        return "overdue"
    return invoice.payment_status


def days_overdue(invoice: Invoice, today: date) -> int | None:
    if effective_status(invoice, today) != "overdue" or invoice.due_date is None:
        return None
    return (today - invoice.due_date).days


def recompute_payment_state(db: Session, invoice: Invoice) -> None:
    db.flush()
    paid = db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.invoice_id == invoice.id)
    )
    paid = Decimal(paid or 0)
    invoice.amount_paid = money.quantize(paid, invoice.currency)
    total = invoice.total_amount
    if total is not None and total <= 0:
        # Zero or negative total (e.g. a credit note): nothing is owed, so it is settled - never overdue.
        invoice.payment_status = PaymentStatus.PAID.value
        invoice.paid_on = None
    elif total is not None and invoice.amount_paid >= total:
        invoice.payment_status = PaymentStatus.PAID.value
        invoice.paid_on = db.scalar(select(func.max(Payment.paid_on)).where(Payment.invoice_id == invoice.id))
    elif invoice.amount_paid > 0:
        invoice.payment_status = PaymentStatus.PARTIALLY_PAID.value
        invoice.paid_on = None
    else:
        invoice.payment_status = PaymentStatus.UNPAID.value
        invoice.paid_on = None


def totals_check(invoice: Invoice) -> str:
    """ok | mismatch | incomplete - does subtotal + tax equal total (within one minor unit)?"""
    if invoice.subtotal is None or invoice.tax_amount is None or invoice.total_amount is None:
        return "incomplete"
    diff = abs(invoice.subtotal + invoice.tax_amount - invoice.total_amount)
    return "ok" if diff <= money.tolerance(invoice.currency) else "mismatch"


def line_items_check(invoice: Invoice) -> str:
    """ok | mismatch | none"""
    amounts = [li.amount for li in invoice.line_items]
    if not amounts or any(a is None for a in amounts):
        return "none"
    items_sum = sum((a for a in amounts if a is not None), Decimal(0))
    tol = money.tolerance(invoice.currency) * max(1, len(amounts))
    targets = [t for t in (invoice.subtotal, invoice.total_amount) if t is not None]
    if not targets:
        return "none"
    return "ok" if any(abs(items_sum - t) <= tol for t in targets) else "mismatch"


def review_issues(invoice: Invoice) -> list[dict[str, str]]:
    """Everything a reviewer should look at before confirming."""
    threshold = get_settings().low_confidence_threshold
    issues: list[dict[str, str]] = []
    for field in REQUIRED_FOR_CONFIRMATION:
        if getattr(invoice, field) in (None, ""):
            issues.append(
                {
                    "field": field,
                    "kind": "missing",
                    "message": f"{field.replace('_', ' ').capitalize()} is required.",
                }
            )
    if invoice.field_sources.get("currency") == "default":
        issues.append(
            {
                "field": "currency",
                "kind": "unverified",
                "message": "Currency was not found in the document; the workspace default was used.",
            }
        )
    for field, source in (invoice.field_sources or {}).items():
        if source != "extracted":
            continue
        conf = (invoice.field_confidence or {}).get(field)
        if conf is None or conf < threshold:
            pct = "unknown" if conf is None else f"{round(conf * 100)}%"
            issues.append(
                {"field": field, "kind": "low_confidence", "message": f"Low extraction confidence ({pct})."}
            )
    if totals_check(invoice) == "mismatch":
        issues.append(
            {
                "field": "total_amount",
                "kind": "inconsistent",
                "message": "Subtotal + tax does not equal the total.",
            }
        )
    if invoice.total_amount is not None and invoice.total_amount <= 0:
        issues.append(
            {
                "field": "total_amount",
                "kind": "inconsistent",
                "message": "Total is zero or negative (a credit note?). It will be treated as settled with nothing to pay.",
            }
        )
    if line_items_check(invoice) == "mismatch":
        issues.append(
            {
                "field": "line_items",
                "kind": "inconsistent",
                "message": "Line items do not add up to the subtotal or total.",
            }
        )
    if invoice.invoice_date and invoice.due_date and invoice.due_date < invoice.invoice_date:
        issues.append(
            {"field": "due_date", "kind": "inconsistent", "message": "Due date is before the invoice date."}
        )
    return issues


def blocking_issues(issues: list[dict[str, str]]) -> list[dict[str, str]]:
    return [i for i in issues if i["kind"] == "missing"]


def needs_acknowledgement(issues: list[dict[str, str]]) -> list[dict[str, str]]:
    return [i for i in issues if i["kind"] in ("low_confidence", "inconsistent", "unverified")]


def amount_str(value: Decimal | None, currency: str) -> str | None:
    return money.fmt(value, currency)


def summary_dict(inv: Invoice, today: date, category_name: str | None = None) -> dict[str, Any]:
    c = inv.currency
    return {
        "id": str(inv.id),
        "invoice_number": inv.invoice_number,
        "supplier_name": inv.supplier_name,
        "invoice_date": inv.invoice_date.isoformat() if inv.invoice_date else None,
        "due_date": inv.due_date.isoformat() if inv.due_date else None,
        "currency": c,
        "subtotal": amount_str(inv.subtotal, c),
        "tax_amount": amount_str(inv.tax_amount, c),
        "total_amount": amount_str(inv.total_amount, c),
        "amount_paid": amount_str(inv.amount_paid, c),
        "outstanding": amount_str(outstanding(inv), c),
        "payment_status": inv.payment_status,
        "status": effective_status(inv, today),
        "days_overdue": days_overdue(inv, today),
        "review_status": inv.review_status,
        "source": inv.source,
        "category_id": str(inv.category_id) if inv.category_id else None,
        "category_name": category_name,
        "created_at": inv.created_at.isoformat(),
        "updated_at": inv.updated_at.isoformat(),
    }
