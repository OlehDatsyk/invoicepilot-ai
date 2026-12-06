"""Dashboard, analytics and exports (CSV and PDF). Every query is scoped to the caller's workspace."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import WorkspaceContext, workspace_context
from app.models import Category, Invoice, Payment, ReviewStatus
from app.ratelimit import enforce
from app.routers.invoices import InvoiceQuery, apply_filters
from app.services import analytics as an
from app.services import audit, money
from app.services import invoices as svc
from app.services.pdf_report import build_report_pdf

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["reports"])

CSV_COLUMNS = [
    "invoice_number",
    "supplier_name",
    "supplier_email",
    "supplier_tax_id",
    "invoice_date",
    "due_date",
    "currency",
    "subtotal",
    "tax_amount",
    "total_amount",
    "amount_paid",
    "outstanding",
    "status",
    "review_status",
    "paid_on",
    "category",
    "payment_reference",
    "description",
    "notes",
    "source",
    "id",
]
MAX_EXPORT_ROWS = 50_000


def csv_safe(value: Any) -> str:
    """Prevent CSV/formula injection in spreadsheet apps: text starting with = + - @ tab or CR gets a
    leading apostrophe. Plain numbers (including negatives) are left untouched."""
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in "=+-@\t\r":
        try:
            Decimal(text)
            return text
        except Exception:
            return "'" + text
    return text


def _default_range(ctx: WorkspaceContext, date_from: date | None, date_to: date | None) -> tuple[date, date]:
    today = svc.workspace_today(ctx.workspace)
    end = date_to or today
    start = date_from or an.add_months(an.month_start(end), -11)
    if start > end:
        raise HTTPException(status_code=422, detail="date_from must be on or before date_to.")
    if (end - start).days > 366 * 5:
        raise HTTPException(status_code=422, detail="The date range can be at most 5 years.")
    return start, end


@router.get("/dashboard")
def dashboard(
    ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return an.dashboard(db, ctx.workspace)


@router.get("/analytics")
def analytics(
    date_from: date | None = None,
    date_to: date | None = None,
    currency: str | None = Query(None, min_length=3, max_length=3),
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    start, end = _default_range(ctx, date_from, date_to)
    cur = (currency or "").upper() or None
    if cur is None:
        used = an.currencies_in_use(db, ctx.workspace_id)
        cur = (
            ctx.workspace.default_currency
            if (ctx.workspace.default_currency in used or not used)
            else used[0]
        )
    if not money.is_currency(cur):
        raise HTTPException(status_code=422, detail="Unsupported currency code.")
    return an.analytics(db, ctx.workspace, start, end, cur)


@router.get("/exports/invoices.csv")
def export_invoices_csv(
    request: Request,
    filters: InvoiceQuery = Depends(),
    include_drafts: bool = False,
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> Response:
    enforce(request, "export", limit=30, window_seconds=300, subject=str(ctx.user.id))
    today = svc.workspace_today(ctx.workspace)
    stmt = apply_filters(select(Invoice), ctx, **filters.kw)
    if not include_drafts and filters.kw.get("status_") != "pending_review":
        stmt = stmt.where(Invoice.review_status == ReviewStatus.CONFIRMED.value)
    rows = db.scalars(
        stmt.order_by(Invoice.invoice_date.desc().nulls_last(), Invoice.created_at.desc()).limit(
            MAX_EXPORT_ROWS + 1
        )
    ).all()
    if len(rows) > MAX_EXPORT_ROWS:
        raise HTTPException(
            status_code=422, detail=f"More than {MAX_EXPORT_ROWS} invoices match. Narrow the filters."
        )
    cats: dict[uuid.UUID | None, str] = dict(
        db.execute(select(Category.id, Category.name).where(Category.workspace_id == ctx.workspace_id))
        .tuples()
        .all()
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(CSV_COLUMNS)
    for inv in rows:
        s = svc.summary_dict(inv, today, cats.get(inv.category_id))
        record = {
            **s,
            "supplier_email": inv.supplier_email,
            "supplier_tax_id": inv.supplier_tax_id,
            "paid_on": inv.paid_on.isoformat() if inv.paid_on else None,
            "category": s["category_name"],
            "payment_reference": inv.payment_reference,
            "description": inv.description,
            "notes": inv.notes,
        }
        writer.writerow([csv_safe(record.get(c)) for c in CSV_COLUMNS])
    audit.record(
        db,
        "export.invoices_csv",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        details={"rows": len(rows)},
        ip_address=ctx.ip,
    )
    db.commit()
    stamp = datetime.now().strftime("%Y%m%d")
    return Response(
        content="\ufeff" + buf.getvalue(),  # BOM so Excel opens UTF-8 correctly
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="invoices-{stamp}.csv"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/exports/payments.csv")
def export_payments_csv(
    request: Request,
    date_from: date | None = None,
    date_to: date | None = None,
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> Response:
    enforce(request, "export", limit=30, window_seconds=300, subject=str(ctx.user.id))
    stmt = (
        select(Payment, Invoice.currency, Invoice.invoice_number, Invoice.supplier_name)
        .join(Invoice, and_(Invoice.id == Payment.invoice_id, Invoice.workspace_id == ctx.workspace_id))
        .where(Payment.workspace_id == ctx.workspace_id)
    )
    if date_from:
        stmt = stmt.where(Payment.paid_on >= date_from)
    if date_to:
        stmt = stmt.where(Payment.paid_on <= date_to)
    rows = db.execute(stmt.order_by(Payment.paid_on.desc()).limit(MAX_EXPORT_ROWS)).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "paid_on",
            "amount",
            "currency",
            "method",
            "reference",
            "invoice_number",
            "supplier_name",
            "notes",
            "invoice_id",
            "id",
        ]
    )
    for p, cur, num, sup in rows:
        writer.writerow(
            [
                csv_safe(v)
                for v in (
                    p.paid_on.isoformat(),
                    money.fmt(p.amount, cur),
                    cur,
                    p.method,
                    p.reference,
                    num,
                    sup,
                    p.notes,
                    p.invoice_id,
                    p.id,
                )
            ]
        )
    audit.record(
        db,
        "export.payments_csv",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        details={"rows": len(rows)},
        ip_address=ctx.ip,
    )
    db.commit()
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="payments.csv"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/exports/report.pdf")
def export_report_pdf(
    request: Request,
    date_from: date | None = None,
    date_to: date | None = None,
    currency: str | None = Query(None, min_length=3, max_length=3),
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> Response:
    enforce(request, "export", limit=30, window_seconds=300, subject=str(ctx.user.id))
    start, end = _default_range(ctx, date_from, date_to)
    cur = (currency or ctx.workspace.default_currency).upper()
    if not money.is_currency(cur):
        raise HTTPException(status_code=422, detail="Unsupported currency code.")
    data = an.analytics(db, ctx.workspace, start, end, cur)
    today = svc.workspace_today(ctx.workspace)
    invoices = db.scalars(
        select(Invoice)
        .where(
            Invoice.workspace_id == ctx.workspace_id,
            Invoice.review_status == ReviewStatus.CONFIRMED.value,
            Invoice.currency == cur,
            Invoice.invoice_date >= start,
            Invoice.invoice_date <= end,
        )
        .order_by(Invoice.invoice_date, Invoice.created_at)
        .limit(2000)
    ).all()
    rows = [svc.summary_dict(i, today) for i in invoices]
    pdf = build_report_pdf(ctx.workspace.name, data, rows, generated_by=ctx.user.full_name or ctx.user.email)
    audit.record(
        db,
        "export.report_pdf",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        details={"from": start.isoformat(), "to": end.isoformat(), "currency": cur},
        ip_address=ctx.ip,
    )
    db.commit()
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="invoice-report-{start.isoformat()}-{end.isoformat()}-{cur}.pdf"',
            "Cache-Control": "private, no-store",
        },
    )
