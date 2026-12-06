"""Invoices: list/search/filter, manual create, detail, edit, review/confirm, delete, duplicates,
payments and suppliers."""

from __future__ import annotations

import contextlib
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import Select, and_, asc, desc, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import WorkspaceContext, get_scoped, require_role, workspace_context
from app.models import (
    PAYMENT_METHODS,
    Category,
    Document,
    Invoice,
    InvoiceLineItem,
    Payment,
    PaymentStatus,
    ReviewStatus,
    Role,
    User,
)
from app.ratelimit import enforce
from app.services import audit, duplicates, money
from app.services import invoices as svc
from app.services.storage import StorageError, get_storage

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["invoices"])

TEXT_FIELDS = (
    "invoice_number",
    "supplier_name",
    "supplier_email",
    "supplier_phone",
    "supplier_address",
    "supplier_tax_id",
    "payment_reference",
)
TRACKED_FIELDS = (
    *TEXT_FIELDS,
    "invoice_date",
    "due_date",
    "currency",
    "subtotal",
    "tax_amount",
    "total_amount",
)
StatusFilter = Literal[
    "paid", "unpaid", "partially_paid", "overdue", "outstanding", "pending_review", "confirmed"
]
SortField = Literal[
    "invoice_date", "due_date", "total_amount", "supplier_name", "invoice_number", "created_at", "status"
]

AmountIn = Decimal | None


def _clean(v: Any) -> Any:
    if isinstance(v, str):
        v = " ".join(v.split()) if "\n" not in v else v.strip()
        return v or None
    return v


class LineItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str = Field(default="", max_length=1000)
    quantity: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    unit_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=7, decimal_places=4)
    amount: Decimal | None = Field(default=None, max_digits=18, decimal_places=3)


class InvoiceFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invoice_number: str | None = Field(default=None, max_length=100)
    supplier_name: str | None = Field(default=None, max_length=200)
    supplier_email: EmailStr | None = None
    supplier_phone: str | None = Field(default=None, max_length=60)
    supplier_address: str | None = Field(default=None, max_length=1000)
    supplier_tax_id: str | None = Field(default=None, max_length=64)
    invoice_date: date | None = None
    due_date: date | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    subtotal: AmountIn = Field(default=None, max_digits=18, decimal_places=3)
    tax_amount: AmountIn = Field(default=None, max_digits=18, decimal_places=3)
    total_amount: AmountIn = Field(default=None, max_digits=18, decimal_places=3)
    payment_reference: str | None = Field(default=None, max_length=140)
    description: str | None = Field(default=None, max_length=5000)
    notes: str | None = Field(default=None, max_length=5000)
    category_id: uuid.UUID | None = None
    line_items: list[LineItemIn] | None = Field(default=None, max_length=200)

    @field_validator(*TEXT_FIELDS, mode="before")
    @classmethod
    def _strip(cls, v: Any) -> Any:
        return _clean(v)

    @field_validator("supplier_email", mode="before")
    @classmethod
    def _email(cls, v: Any) -> Any:
        return _clean(v)

    @field_validator("currency")
    @classmethod
    def _currency(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.upper()
        if not money.is_currency(v):
            raise ValueError("Unsupported currency code")
        return v

    @field_validator("invoice_date", "due_date")
    @classmethod
    def _date(cls, v: date | None) -> date | None:
        if v is not None and not (1990 <= v.year <= 2100):
            raise ValueError("Date must be between 1990 and 2100")
        return v


class InvoiceCreate(InvoiceFields):
    save_as_draft: bool = False


class ConfirmIn(BaseModel):
    acknowledge_warnings: bool = False


class PaymentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=3)
    paid_on: date
    method: Literal["bank_transfer", "card", "cash", "cheque", "direct_debit", "other"] = "bank_transfer"
    reference: str = Field(default="", max_length=140)
    notes: str = Field(default="", max_length=2000)


class MarkPaidIn(BaseModel):
    paid_on: date | None = None
    method: Literal["bank_transfer", "card", "cash", "cheque", "direct_debit", "other"] = "bank_transfer"
    reference: str = Field(default="", max_length=140)


# --------------------------------------------------------------------------- helpers


def _bad(detail: str, code: int = 422) -> HTTPException:
    return HTTPException(status_code=code, detail=detail)


def _check_amount(value: Decimal | None, currency: str, label: str) -> Decimal | None:
    if value is None:
        return None
    if not value.is_finite():
        raise _bad(f"{label} is not a valid amount.")
    if money.has_excess_precision(value, currency):
        places = money.exponent(currency)
        raise _bad(
            f"{label} has more than {places} decimal place{'s' if places != 1 else ''}, which {currency} does not allow."
        )
    if abs(value) > money.MAX_ABS:
        raise _bad(f"{label} is too large.")
    return money.quantize(value, currency)


def _line_items(invoice: Invoice, items: list[LineItemIn], currency: str) -> list[InvoiceLineItem]:
    return [
        InvoiceLineItem(
            workspace_id=invoice.workspace_id,
            position=i,
            description=(li.description or "").strip(),
            quantity=li.quantity,
            unit_price=li.unit_price,
            tax_rate=li.tax_rate,
            amount=_check_amount(li.amount, currency, f"Line {i + 1} amount"),
        )
        for i, li in enumerate(items)
    ]


def _category_name(db: Session, invoice: Invoice) -> str | None:
    if not invoice.category_id:
        return None
    return db.scalar(select(Category.name).where(Category.id == invoice.category_id))


def _check_category(db: Session, ctx: WorkspaceContext, category_id: uuid.UUID | None) -> None:
    if category_id is not None:
        get_scoped(db, Category, category_id, ctx, "Category")


def _num(v: Decimal | None) -> str | None:
    return None if v is None else format(v.normalize(), "f")


def _payment_out(p: Payment, currency: str, recorded_by: str | None = None) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "invoice_id": str(p.invoice_id),
        "amount": money.fmt(p.amount, currency),
        "currency": currency,
        "paid_on": p.paid_on.isoformat(),
        "method": p.method,
        "reference": p.reference,
        "notes": p.notes,
        "recorded_by": recorded_by,
        "created_at": p.created_at.isoformat(),
    }


def _document_out(d: Document) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "invoice_id": str(d.invoice_id) if d.invoice_id else None,
        "filename": d.original_filename,
        "content_type": d.content_type,
        "size_bytes": d.size_bytes,
        "page_count": d.page_count,
        "sha256": d.sha256,
        "scan_status": d.scan_status,
        "extraction_status": d.extraction_status,
        "extraction_provider": d.extraction_provider,
        "extraction_error": d.extraction_error,
        "created_at": d.created_at.isoformat(),
    }


def invoice_detail(db: Session, ctx: WorkspaceContext, invoice: Invoice) -> dict[str, Any]:
    today = svc.workspace_today(ctx.workspace)
    c = invoice.currency
    out = svc.summary_dict(invoice, today, _category_name(db, invoice))
    payments = db.execute(
        select(Payment, User.full_name, User.email)
        .outerjoin(User, User.id == Payment.recorded_by)
        .where(Payment.invoice_id == invoice.id, Payment.workspace_id == ctx.workspace_id)
        .order_by(Payment.paid_on, Payment.created_at)
    ).all()
    docs = db.scalars(
        select(Document)
        .where(Document.invoice_id == invoice.id, Document.workspace_id == ctx.workspace_id)
        .order_by(Document.created_at)
    ).all()
    issues = svc.review_issues(invoice) if invoice.review_status == ReviewStatus.NEEDS_REVIEW.value else []
    out.update(
        {
            "supplier_email": invoice.supplier_email,
            "supplier_phone": invoice.supplier_phone,
            "supplier_address": invoice.supplier_address,
            "supplier_tax_id": invoice.supplier_tax_id,
            "payment_reference": invoice.payment_reference,
            "description": invoice.description,
            "notes": invoice.notes,
            "paid_on": invoice.paid_on.isoformat() if invoice.paid_on else None,
            "line_items": [
                {
                    "id": str(li.id),
                    "description": li.description,
                    "quantity": _num(li.quantity),
                    "unit_price": _num(li.unit_price),
                    "tax_rate": _num(li.tax_rate),
                    "amount": money.fmt(li.amount, c),
                    "confidence": li.confidence,
                }
                for li in invoice.line_items
            ],
            "field_sources": invoice.field_sources or {},
            "field_confidence": invoice.field_confidence or {},
            "extraction_warnings": invoice.extraction_warnings or [],
            "extraction_provider": invoice.extraction_provider,
            "totals_check": svc.totals_check(invoice),
            "line_items_check": svc.line_items_check(invoice),
            "review_issues": issues,
            "confirmed_at": invoice.confirmed_at.isoformat() if invoice.confirmed_at else None,
            "payments": [_payment_out(p, c, name or email) for p, name, email in payments],
            "documents": [_document_out(d) for d in docs],
            "possible_duplicates": duplicates.find_duplicates(db, invoice),
        }
    )
    return out


def _load(db: Session, ctx: WorkspaceContext, invoice_id: uuid.UUID) -> Invoice:
    return get_scoped(db, Invoice, invoice_id, ctx, "Invoice")


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def apply_filters(
    stmt: Select[Any],
    ctx: WorkspaceContext,
    *,
    q: str | None = None,
    supplier: str | None = None,
    status_: str | None = None,
    category_id: uuid.UUID | None = None,
    uncategorised: bool = False,
    currency: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    due_from: date | None = None,
    due_to: date | None = None,
    min_amount: Decimal | None = None,
    max_amount: Decimal | None = None,
    source: str | None = None,
) -> Select[Any]:
    """Shared by the invoice list and the exports so both see exactly the same rows."""
    today = svc.workspace_today(ctx.workspace)
    stmt = stmt.where(Invoice.workspace_id == ctx.workspace_id)
    if q:
        pattern = f"%{_escape_like(q.strip())}%"
        stmt = stmt.where(
            or_(
                Invoice.invoice_number.ilike(pattern, escape="\\"),
                Invoice.supplier_name.ilike(pattern, escape="\\"),
                Invoice.description.ilike(pattern, escape="\\"),
                Invoice.notes.ilike(pattern, escape="\\"),
                Invoice.payment_reference.ilike(pattern, escape="\\"),
            )
        )
    if supplier:
        stmt = stmt.where(Invoice.supplier_key == svc.supplier_key(supplier))
    confirmed = Invoice.review_status == ReviewStatus.CONFIRMED.value
    not_paid = Invoice.payment_status != PaymentStatus.PAID.value
    overdue = and_(confirmed, not_paid, Invoice.due_date < today)
    if status_ == "pending_review":
        stmt = stmt.where(Invoice.review_status == ReviewStatus.NEEDS_REVIEW.value)
    elif status_ == "confirmed":
        stmt = stmt.where(confirmed)
    elif status_ == "paid":
        stmt = stmt.where(confirmed, Invoice.payment_status == PaymentStatus.PAID.value)
    elif status_ == "overdue":
        stmt = stmt.where(overdue)
    elif status_ == "outstanding":
        stmt = stmt.where(confirmed, not_paid)
    elif status_ in ("unpaid", "partially_paid"):
        stmt = stmt.where(
            confirmed,
            Invoice.payment_status == status_,
            or_(Invoice.due_date.is_(None), Invoice.due_date >= today),
        )
    if uncategorised:
        stmt = stmt.where(Invoice.category_id.is_(None))
    elif category_id:
        stmt = stmt.where(Invoice.category_id == category_id)
    if currency:
        stmt = stmt.where(Invoice.currency == currency.upper())
    if date_from:
        stmt = stmt.where(Invoice.invoice_date >= date_from)
    if date_to:
        stmt = stmt.where(Invoice.invoice_date <= date_to)
    if due_from:
        stmt = stmt.where(Invoice.due_date >= due_from)
    if due_to:
        stmt = stmt.where(Invoice.due_date <= due_to)
    if min_amount is not None:
        stmt = stmt.where(Invoice.total_amount >= min_amount)
    if max_amount is not None:
        stmt = stmt.where(Invoice.total_amount <= max_amount)
    if source in ("manual", "upload"):
        stmt = stmt.where(Invoice.source == source)
    return stmt


class InvoiceQuery:
    """Query-string filters shared by list and export endpoints."""

    def __init__(
        self,
        q: str | None = Query(None, max_length=200),
        supplier: str | None = Query(None, max_length=200),
        status: StatusFilter | None = None,
        category_id: uuid.UUID | None = None,
        uncategorised: bool = False,
        currency: str | None = Query(None, min_length=3, max_length=3),
        date_from: date | None = None,
        date_to: date | None = None,
        due_from: date | None = None,
        due_to: date | None = None,
        min_amount: Decimal | None = Query(None, max_digits=18, decimal_places=3),
        max_amount: Decimal | None = Query(None, max_digits=18, decimal_places=3),
        source: Literal["manual", "upload"] | None = None,
    ) -> None:
        if date_from and date_to and date_from > date_to:
            raise _bad("date_from must be on or before date_to.")
        self.kw: dict[str, Any] = {
            "q": q,
            "supplier": supplier,
            "status_": status,
            "category_id": category_id,
            "uncategorised": uncategorised,
            "currency": currency,
            "date_from": date_from,
            "date_to": date_to,
            "due_from": due_from,
            "due_to": due_to,
            "min_amount": min_amount,
            "max_amount": max_amount,
            "source": source,
        }


SORT_COLUMNS: dict[str, Any] = {
    "invoice_date": Invoice.invoice_date,
    "due_date": Invoice.due_date,
    "total_amount": Invoice.total_amount,
    "supplier_name": func.lower(Invoice.supplier_name),
    "invoice_number": Invoice.invoice_number,
    "created_at": Invoice.created_at,
    "status": Invoice.payment_status,
}


# --------------------------------------------------------------------------- list / create


@router.get("/invoices")
def list_invoices(
    filters: InvoiceQuery = Depends(),
    sort: SortField = "invoice_date",
    order: Literal["asc", "desc"] = "desc",
    page: int = Query(1, ge=1, le=10_000),
    page_size: int = Query(25, ge=1, le=100),
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    today = svc.workspace_today(ctx.workspace)
    base = apply_filters(select(Invoice), ctx, **filters.kw)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    column = SORT_COLUMNS[sort]
    direction = asc(column).nulls_last() if order == "asc" else desc(column).nulls_last()
    rows = db.scalars(
        base.order_by(direction, Invoice.created_at.desc()).limit(page_size).offset((page - 1) * page_size)
    ).all()
    cats: dict[uuid.UUID | None, str] = dict(
        db.execute(select(Category.id, Category.name).where(Category.workspace_id == ctx.workspace_id))
        .tuples()
        .all()
    )
    sums = db.execute(
        apply_filters(
            select(
                Invoice.currency,
                func.count(),
                func.coalesce(func.sum(Invoice.total_amount), 0),
                func.coalesce(func.sum(Invoice.total_amount - Invoice.amount_paid), 0),
            ),
            ctx,
            **filters.kw,
        )
        .where(Invoice.review_status == ReviewStatus.CONFIRMED.value)
        .group_by(Invoice.currency)
        .order_by(Invoice.currency)
    ).all()
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [svc.summary_dict(i, today, cats.get(i.category_id)) for i in rows],
        "totals_by_currency": [
            {
                "currency": cur,
                "count": n,
                "total": money.fmt(Decimal(t), cur),
                "outstanding": money.fmt(Decimal(o), cur),
            }
            for cur, n, t, o in sums
        ],
    }


def _assign_fields(
    db: Session,
    ctx: WorkspaceContext,
    invoice: Invoice,
    body: InvoiceFields,
    provided: set[str],
    *,
    creating: bool,
) -> list[str]:
    """Apply provided fields, tracking provenance. Returns the names of fields that changed."""
    changed: list[str] = []
    sources = dict(invoice.field_sources or {})
    confidence = dict(invoice.field_confidence or {})

    def mark(field: str) -> None:
        # "edited" = an extracted value a person changed; "manual" = typed by a person from the start.
        changed.append(field)
        previous = sources.get(field)
        sources[field] = "edited" if not creating and previous in ("extracted", "edited") else "manual"
        confidence.pop(field, None)

    new_currency = body.currency if "currency" in provided and body.currency else invoice.currency
    if new_currency != invoice.currency:
        if invoice.amount_paid and invoice.amount_paid > 0:
            raise _bad("The currency cannot be changed after payments have been recorded.")
        invoice.currency = new_currency
        mark("currency")
    elif "currency" in provided and body.currency and sources.get("currency") == "default":
        mark("currency")  # the reviewer confirmed the default currency explicitly

    for field in TRACKED_FIELDS:
        if field == "currency" or field not in provided:
            continue
        value = getattr(body, field)
        if field in ("subtotal", "tax_amount", "total_amount"):
            value = _check_amount(value, invoice.currency, field.replace("_", " ").capitalize())
        if field == "supplier_email" and value is not None:
            value = str(value)
        if getattr(invoice, field) != value:
            setattr(invoice, field, value)
            mark(field)

    # Amounts that were not resent still have to fit the (possibly new) currency.
    for field in ("subtotal", "tax_amount", "total_amount"):
        current = getattr(invoice, field)
        if current is not None:
            setattr(
                invoice, field, _check_amount(current, invoice.currency, field.replace("_", " ").capitalize())
            )

    for field in ("description", "notes"):
        if field in provided:
            new = (getattr(body, field) or "").strip()
            if new != getattr(invoice, field):
                setattr(invoice, field, new)
                changed.append(field)
    if "category_id" in provided and body.category_id != invoice.category_id:
        _check_category(db, ctx, body.category_id)
        invoice.category_id = body.category_id
        changed.append("category_id")
    if "line_items" in provided and body.line_items is not None:
        invoice.line_items.clear()
        db.flush()
        invoice.line_items.extend(_line_items(invoice, body.line_items, invoice.currency))
        mark("line_items")

    if (
        invoice.total_amount is not None
        and invoice.amount_paid
        and invoice.total_amount < invoice.amount_paid
    ):
        raise _bad("The total cannot be less than the amount already paid. Remove payments first.")
    if (
        invoice.invoice_date
        and invoice.due_date
        and invoice.due_date < invoice.invoice_date
        and invoice.review_status == ReviewStatus.CONFIRMED.value
    ):
        raise _bad("The due date cannot be before the invoice date.")

    invoice.supplier_key = svc.supplier_key(invoice.supplier_name)
    invoice.invoice_number_key = svc.invoice_number_key(invoice.invoice_number)
    invoice.field_sources = sources
    invoice.field_confidence = confidence
    return changed


@router.post("/invoices", status_code=status.HTTP_201_CREATED)
def create_invoice(
    body: InvoiceCreate,
    request: Request,
    ctx: WorkspaceContext = Depends(require_role(Role.EDITOR)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    enforce(request, "create-invoice", limit=120, window_seconds=600, subject=str(ctx.user.id))
    invoice = Invoice(
        workspace_id=ctx.workspace_id,
        currency=body.currency or ctx.workspace.default_currency,
        review_status=ReviewStatus.NEEDS_REVIEW.value,
        source="manual",
        created_by=ctx.user.id,
        field_sources={},
        field_confidence={},
        extraction_warnings=[],
    )
    db.add(invoice)
    provided = set(body.model_fields_set) | {"currency"}
    _assign_fields(db, ctx, invoice, body, provided, creating=True)
    if not body.save_as_draft:
        problems = svc.blocking_issues(svc.review_issues(invoice))
        if problems:
            raise HTTPException(
                status_code=422,
                detail="Some required fields are missing: "
                + ", ".join(p["field"].replace("_", " ") for p in problems)
                + ". Fill them in or save as a draft.",
            )
        if invoice.invoice_date and invoice.due_date and invoice.due_date < invoice.invoice_date:
            raise _bad("The due date cannot be before the invoice date.")
        invoice.review_status = ReviewStatus.CONFIRMED.value
        invoice.confirmed_by = ctx.user.id
        invoice.confirmed_at = func.now()
    svc.recompute_payment_state(db, invoice)
    audit.record(
        db,
        "invoice.created",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="invoice",
        target_id=invoice.id,
        details={"draft": body.save_as_draft},
        ip_address=ctx.ip,
    )
    db.commit()
    db.refresh(invoice)
    return invoice_detail(db, ctx, invoice)


# --------------------------------------------------------------------------- detail / edit / confirm / delete


@router.get("/invoices/{invoice_id}")
def get_invoice(
    invoice_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return invoice_detail(db, ctx, _load(db, ctx, invoice_id))


@router.patch("/invoices/{invoice_id}")
def update_invoice(
    invoice_id: uuid.UUID,
    body: InvoiceFields,
    ctx: WorkspaceContext = Depends(require_role(Role.EDITOR)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    invoice = _load(db, ctx, invoice_id)
    was_confirmed = invoice.review_status == ReviewStatus.CONFIRMED.value
    changed = _assign_fields(db, ctx, invoice, body, set(body.model_fields_set), creating=False)
    if was_confirmed:
        problems = svc.blocking_issues(svc.review_issues(invoice))
        if problems:
            raise _bad(
                "A confirmed invoice needs: "
                + ", ".join(p["field"].replace("_", " ") for p in problems)
                + "."
            )
    if changed:
        svc.recompute_payment_state(db, invoice)
        audit.record(
            db,
            "invoice.updated",
            workspace_id=ctx.workspace_id,
            user_id=ctx.user.id,
            target_type="invoice",
            target_id=invoice.id,
            details={"fields": sorted(set(changed))},
            ip_address=ctx.ip,
        )
    db.commit()
    db.refresh(invoice)
    return invoice_detail(db, ctx, invoice)


@router.post("/invoices/{invoice_id}/confirm")
def confirm_invoice(
    invoice_id: uuid.UUID,
    body: ConfirmIn,
    ctx: WorkspaceContext = Depends(require_role(Role.EDITOR)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Finalise a reviewed draft. Missing required fields block confirmation; low-confidence, unverified
    or inconsistent values require an explicit acknowledgement from the reviewer."""
    invoice = _load(db, ctx, invoice_id)
    if invoice.review_status == ReviewStatus.CONFIRMED.value:
        raise _bad("This invoice is already confirmed.", 409)
    issues = svc.review_issues(invoice)
    blocking = svc.blocking_issues(issues)
    if blocking:
        raise HTTPException(
            status_code=422, detail={"message": "Required fields are missing.", "issues": blocking}
        )
    pending = svc.needs_acknowledgement(issues)
    if pending and not body.acknowledge_warnings:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Some values have low confidence or do not add up. Check them, then confirm again with acknowledge_warnings.",
                "issues": pending,
            },
        )
    invoice.review_status = ReviewStatus.CONFIRMED.value
    invoice.confirmed_by = ctx.user.id
    invoice.confirmed_at = func.now()
    svc.recompute_payment_state(db, invoice)
    audit.record(
        db,
        "invoice.confirmed",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="invoice",
        target_id=invoice.id,
        details={"acknowledged": [f"{i['field']}:{i['kind']}" for i in pending]},
        ip_address=ctx.ip,
    )
    db.commit()
    db.refresh(invoice)
    return invoice_detail(db, ctx, invoice)


@router.post("/invoices/{invoice_id}/reopen")
def reopen_invoice(
    invoice_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.EDITOR)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    invoice = _load(db, ctx, invoice_id)
    if invoice.review_status != ReviewStatus.CONFIRMED.value:
        raise _bad("Only confirmed invoices can be reopened for review.", 409)
    if invoice.amount_paid > 0:
        raise _bad("Invoices with recorded payments cannot be reopened. Remove the payments first.", 409)
    invoice.review_status = ReviewStatus.NEEDS_REVIEW.value
    invoice.confirmed_at = None
    invoice.confirmed_by = None
    audit.record(
        db,
        "invoice.reopened",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="invoice",
        target_id=invoice.id,
        ip_address=ctx.ip,
    )
    db.commit()
    return invoice_detail(db, ctx, invoice)


@router.delete("/invoices/{invoice_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_invoice(
    invoice_id: uuid.UUID,
    delete_documents: bool = False,
    ctx: WorkspaceContext = Depends(require_role(Role.ADMIN)),
    db: Session = Depends(get_db),
) -> Response:
    """Delete an invoice with its line items and payments. Attached documents are kept in the document
    library unless ``delete_documents=true``."""
    invoice = _load(db, ctx, invoice_id)
    docs = db.scalars(
        select(Document).where(Document.invoice_id == invoice.id, Document.workspace_id == ctx.workspace_id)
    ).all()
    removed = 0
    if delete_documents:
        for d in docs:
            with contextlib.suppress(StorageError, OSError):
                get_storage(d.storage_backend).delete(db, d.id, d.storage_key)
            db.delete(d)
            removed += 1
    else:
        for d in docs:
            d.invoice_id = None
    audit.record(
        db,
        "invoice.deleted",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="invoice",
        target_id=invoice.id,
        details={
            "invoice_number": invoice.invoice_number,
            "supplier": invoice.supplier_name,
            "total": money.fmt(invoice.total_amount, invoice.currency),
            "currency": invoice.currency,
            "documents_deleted": removed,
        },
        ip_address=ctx.ip,
    )
    db.delete(invoice)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- duplicates


@router.get("/invoices/{invoice_id}/duplicates")
def get_duplicates(
    invoice_id: uuid.UUID,
    include_dismissed: bool = False,
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return duplicates.find_duplicates(db, _load(db, ctx, invoice_id), include_dismissed=include_dismissed)


@router.post("/invoices/{invoice_id}/duplicates/{other_id}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
def dismiss_duplicate(
    invoice_id: uuid.UUID,
    other_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.EDITOR)),
    db: Session = Depends(get_db),
) -> Response:
    invoice, other = _load(db, ctx, invoice_id), _load(db, ctx, other_id)
    if invoice.id == other.id:
        raise _bad("An invoice cannot be compared with itself.")
    duplicates.dismiss(db, invoice, other, ctx.user.id)
    audit.record(
        db,
        "invoice.duplicate_dismissed",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="invoice",
        target_id=invoice.id,
        details={"other": str(other.id)},
        ip_address=ctx.ip,
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- payments


def _require_payable(invoice: Invoice) -> Decimal:
    if invoice.review_status != ReviewStatus.CONFIRMED.value:
        raise _bad("Confirm the invoice before recording payments.", 409)
    if invoice.total_amount is None or invoice.total_amount <= 0:
        raise _bad("Payments can only be recorded against invoices with a positive total.", 409)
    remaining = svc.outstanding(invoice)
    assert remaining is not None
    return remaining


def _add_payment(db: Session, ctx: WorkspaceContext, invoice: Invoice, body: PaymentIn) -> Payment:
    remaining = _require_payable(invoice)
    amount = _check_amount(body.amount, invoice.currency, "Payment amount")
    assert amount is not None
    if amount <= 0:
        raise _bad("Payment amount must be greater than zero.")
    if amount > remaining:
        raise _bad(
            f"Payment of {amount} {invoice.currency} is more than the outstanding balance of {remaining} {invoice.currency}."
        )
    today = svc.workspace_today(ctx.workspace)
    if body.paid_on > today + timedelta(days=1):
        raise _bad("The payment date cannot be in the future.")
    if body.paid_on.year < 1990:
        raise _bad("The payment date is not valid.")
    payment = Payment(
        workspace_id=ctx.workspace_id,
        invoice_id=invoice.id,
        amount=amount,
        paid_on=body.paid_on,
        method=body.method,
        reference=body.reference.strip(),
        notes=body.notes.strip(),
        recorded_by=ctx.user.id,
    )
    db.add(payment)
    svc.recompute_payment_state(db, invoice)
    audit.record(
        db,
        "payment.recorded",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="invoice",
        target_id=invoice.id,
        details={"amount": str(amount), "currency": invoice.currency, "method": body.method},
        ip_address=ctx.ip,
    )
    return payment


@router.post("/invoices/{invoice_id}/payments", status_code=status.HTTP_201_CREATED)
def record_payment(
    invoice_id: uuid.UUID,
    body: PaymentIn,
    request: Request,
    ctx: WorkspaceContext = Depends(require_role(Role.EDITOR)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    enforce(request, "payment", limit=120, window_seconds=600, subject=str(ctx.user.id))
    invoice = db.scalar(
        select(Invoice)
        .where(Invoice.id == invoice_id, Invoice.workspace_id == ctx.workspace_id)
        .with_for_update()
    )
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    _add_payment(db, ctx, invoice, body)
    db.commit()
    db.refresh(invoice)
    return invoice_detail(db, ctx, invoice)


@router.post("/invoices/{invoice_id}/mark-paid")
def mark_paid(
    invoice_id: uuid.UUID,
    body: MarkPaidIn,
    ctx: WorkspaceContext = Depends(require_role(Role.EDITOR)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Record one payment for the whole outstanding balance."""
    invoice = db.scalar(
        select(Invoice)
        .where(Invoice.id == invoice_id, Invoice.workspace_id == ctx.workspace_id)
        .with_for_update()
    )
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    remaining = _require_payable(invoice)
    if remaining <= 0:
        raise _bad("This invoice is already fully paid.", 409)
    _add_payment(
        db,
        ctx,
        invoice,
        PaymentIn(
            amount=remaining,
            paid_on=body.paid_on or svc.workspace_today(ctx.workspace),
            method=body.method,
            reference=body.reference,
        ),
    )
    db.commit()
    db.refresh(invoice)
    return invoice_detail(db, ctx, invoice)


@router.delete("/invoices/{invoice_id}/payments/{payment_id}")
def delete_payment(
    invoice_id: uuid.UUID,
    payment_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    invoice = _load(db, ctx, invoice_id)
    payment = db.scalar(
        select(Payment).where(
            Payment.id == payment_id,
            Payment.invoice_id == invoice.id,
            Payment.workspace_id == ctx.workspace_id,
        )
    )
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    details = {
        "amount": str(payment.amount),
        "currency": invoice.currency,
        "paid_on": payment.paid_on.isoformat(),
    }
    db.delete(payment)
    svc.recompute_payment_state(db, invoice)
    audit.record(
        db,
        "payment.deleted",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="invoice",
        target_id=invoice.id,
        details=details,
        ip_address=ctx.ip,
    )
    db.commit()
    db.refresh(invoice)
    return invoice_detail(db, ctx, invoice)


@router.get("/payments")
def list_payments(
    date_from: date | None = None,
    date_to: date | None = None,
    method: str | None = Query(None, max_length=30),
    currency: str | None = Query(None, min_length=3, max_length=3),
    page: int = Query(1, ge=1, le=10_000),
    page_size: int = Query(50, ge=1, le=200),
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = (
        select(Payment, Invoice.currency, Invoice.supplier_name, Invoice.invoice_number)
        .join(Invoice, and_(Invoice.id == Payment.invoice_id, Invoice.workspace_id == ctx.workspace_id))
        .where(Payment.workspace_id == ctx.workspace_id)
    )
    if date_from:
        stmt = stmt.where(Payment.paid_on >= date_from)
    if date_to:
        stmt = stmt.where(Payment.paid_on <= date_to)
    if method:
        if method not in PAYMENT_METHODS:
            raise _bad("Unknown payment method.")
        stmt = stmt.where(Payment.method == method)
    if currency:
        stmt = stmt.where(Invoice.currency == currency.upper())
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(Payment.paid_on.desc(), Payment.created_at.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    ).all()
    sub = stmt.subquery()
    sums = db.execute(
        select(sub.c.currency, func.sum(sub.c.amount)).group_by(sub.c.currency).order_by(sub.c.currency)
    ).all()
    return {
        "total": total,
        "items": [
            {**_payment_out(p, cur), "supplier_name": sup, "invoice_number": num} for p, cur, sup, num in rows
        ],
        "totals_by_currency": [{"currency": c, "total": money.fmt(Decimal(t or 0), c)} for c, t in sums],
    }


# --------------------------------------------------------------------------- suppliers


@router.get("/suppliers")
def list_suppliers(
    ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    rows = db.execute(
        select(
            Invoice.supplier_key,
            func.max(Invoice.supplier_name),
            Invoice.currency,
            func.count(),
            func.coalesce(func.sum(Invoice.total_amount), 0),
            func.coalesce(func.sum(Invoice.total_amount - Invoice.amount_paid), 0),
            func.max(Invoice.invoice_date),
        )
        .where(
            Invoice.workspace_id == ctx.workspace_id,
            Invoice.supplier_key != "",
            Invoice.review_status == ReviewStatus.CONFIRMED.value,
        )
        .group_by(Invoice.supplier_key, Invoice.currency)
        .order_by(Invoice.supplier_key)
    ).all()
    suppliers: dict[str, dict[str, Any]] = {}
    for key, name, cur, n, total, outstanding_, last in rows:
        s = suppliers.setdefault(
            key, {"key": key, "name": name, "invoice_count": 0, "totals": [], "last_invoice_date": None}
        )
        s["invoice_count"] += n
        s["totals"].append(
            {
                "currency": cur,
                "total": money.fmt(Decimal(total), cur),
                "outstanding": money.fmt(Decimal(outstanding_), cur),
            }
        )
        if last and (s["last_invoice_date"] is None or last.isoformat() > s["last_invoice_date"]):
            s["last_invoice_date"] = last.isoformat()
    return list(suppliers.values())
