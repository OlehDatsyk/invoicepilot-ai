"""Dashboard and analytics aggregates, computed in SQL from real records.

Rules: only confirmed invoices count towards financial totals (drafts awaiting review are reported
separately), amounts are summed per currency and never mixed, and "expenses" are dated by invoice date
(accrual view) while "payments" are dated by payment date (cash view).
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.models import (
    AuditEvent,
    Category,
    Document,
    ExtractionStatus,
    Invoice,
    Payment,
    PaymentStatus,
    ReviewStatus,
    User,
    Workspace,
)
from app.services import money
from app.services.invoices import summary_dict, workspace_today

ZERO = Decimal(0)


def _m(value: Any, currency: str) -> str:
    return money.fmt(Decimal(value or 0), currency) or "0"


def month_start(d: date) -> date:
    return d.replace(day=1)


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def month_range(start: date, end: date, cap: int = 60) -> list[date]:
    months: list[date] = []
    current = month_start(start)
    while current <= end and len(months) < cap:
        months.append(current)
        current = add_months(current, 1)
    return months


def _confirmed(workspace_id: uuid.UUID) -> Any:
    return and_(Invoice.workspace_id == workspace_id, Invoice.review_status == ReviewStatus.CONFIRMED.value)


def currencies_in_use(db: Session, workspace_id: uuid.UUID) -> list[str]:
    rows = db.execute(
        select(Invoice.currency, func.count())
        .where(_confirmed(workspace_id))
        .group_by(Invoice.currency)
        .order_by(func.count().desc())
    ).all()
    return [r[0] for r in rows]


def status_totals(
    db: Session, workspace_id: uuid.UUID, today: date, where: Any = None
) -> list[dict[str, Any]]:
    not_paid = Invoice.payment_status != PaymentStatus.PAID.value
    overdue = and_(not_paid, Invoice.due_date < today)
    outstanding = Invoice.total_amount - Invoice.amount_paid
    stmt = (
        select(
            Invoice.currency,
            func.count(),
            func.coalesce(func.sum(Invoice.total_amount), 0),
            func.coalesce(func.sum(Invoice.amount_paid), 0),
            func.coalesce(func.sum(case((not_paid, outstanding), else_=0)), 0),
            func.coalesce(func.sum(case((overdue, outstanding), else_=0)), 0),
            func.count().filter(Invoice.payment_status == PaymentStatus.PAID.value),
            func.count().filter(
                and_(
                    Invoice.payment_status == PaymentStatus.UNPAID.value,
                    ~overdue | Invoice.due_date.is_(None),
                )
            ),
            func.count().filter(
                and_(
                    Invoice.payment_status == PaymentStatus.PARTIALLY_PAID.value,
                    ~overdue | Invoice.due_date.is_(None),
                )
            ),
            func.count().filter(overdue),
            func.coalesce(func.sum(Invoice.tax_amount), 0),
        )
        .where(_confirmed(workspace_id))
        .group_by(Invoice.currency)
    )
    if where is not None:
        stmt = stmt.where(where)
    out = []
    for (
        cur,
        n,
        total,
        paid,
        outstanding_,
        overdue_amt,
        n_paid,
        n_unpaid,
        n_partial,
        n_overdue,
        tax,
    ) in db.execute(stmt).all():
        out.append(
            {
                "currency": cur,
                "invoice_count": n,
                "total_value": _m(total, cur),
                "paid_amount": _m(paid, cur),
                "outstanding_amount": _m(outstanding_, cur),
                "overdue_amount": _m(overdue_amt, cur),
                "tax_amount": _m(tax, cur),
                "paid_count": n_paid,
                "unpaid_count": n_unpaid,
                "partially_paid_count": n_partial,
                "overdue_count": n_overdue,
            }
        )
    return out


def _monthly_expenses(
    db: Session, workspace_id: uuid.UUID, start: date, end: date, currency: str | None
) -> dict[tuple[str, date], dict[str, Decimal]]:
    month = func.date_trunc("month", Invoice.invoice_date).cast(type_=Invoice.invoice_date.type)
    stmt = (
        select(
            Invoice.currency,
            month,
            func.coalesce(func.sum(Invoice.total_amount), 0),
            func.coalesce(func.sum(Invoice.subtotal), 0),
            func.coalesce(func.sum(Invoice.tax_amount), 0),
            func.count(),
        )
        .where(_confirmed(workspace_id), Invoice.invoice_date >= start, Invoice.invoice_date <= end)
        .group_by(Invoice.currency, month)
    )
    if currency:
        stmt = stmt.where(Invoice.currency == currency)
    return {
        (cur, m): {"total": Decimal(t), "subtotal": Decimal(s), "tax": Decimal(x), "count": Decimal(n)}
        for cur, m, t, s, x, n in db.execute(stmt).all()
    }


def _monthly_payments(
    db: Session, workspace_id: uuid.UUID, start: date, end: date, currency: str | None
) -> dict[tuple[str, date], Decimal]:
    month = func.date_trunc("month", Payment.paid_on).cast(type_=Payment.paid_on.type)
    stmt = (
        select(Invoice.currency, month, func.coalesce(func.sum(Payment.amount), 0))
        .join(Invoice, Invoice.id == Payment.invoice_id)
        .where(
            Payment.workspace_id == workspace_id,
            Invoice.workspace_id == workspace_id,
            Payment.paid_on >= start,
            Payment.paid_on <= end,
        )
        .group_by(Invoice.currency, month)
    )
    if currency:
        stmt = stmt.where(Invoice.currency == currency)
    return {(cur, m): Decimal(v) for cur, m, v in db.execute(stmt).all()}


def dashboard(db: Session, workspace: Workspace) -> dict[str, Any]:
    ws = workspace.id
    today = workspace_today(workspace)
    totals = status_totals(db, ws, today)
    currencies = [t["currency"] for t in sorted(totals, key=lambda t: -t["invoice_count"])]
    primary = (
        workspace.default_currency
        if workspace.default_currency in currencies or not currencies
        else currencies[0]
    )

    start = add_months(month_start(today), -11)
    expenses = _monthly_expenses(db, ws, start, today, None)
    payments = _monthly_payments(db, ws, start, today, None)
    monthly = []
    for m in month_range(start, today):
        row: dict[str, Any] = {"month": m.strftime("%Y-%m")}
        for cur in currencies:
            row[cur] = float(expenses.get((cur, m), {}).get("total", ZERO))
            row[f"{cur}_paid"] = float(payments.get((cur, m), ZERO))
        monthly.append(row)

    open_ = and_(_confirmed(ws), Invoice.payment_status != PaymentStatus.PAID.value)
    cats: dict[uuid.UUID | None, str] = dict(
        db.execute(select(Category.id, Category.name).where(Category.workspace_id == ws)).tuples().all()
    )
    upcoming = db.scalars(
        select(Invoice)
        .where(open_, Invoice.due_date >= today, Invoice.due_date <= today + timedelta(days=30))
        .order_by(Invoice.due_date)
        .limit(10)
    ).all()
    overdue = db.scalars(
        select(Invoice).where(open_, Invoice.due_date < today).order_by(Invoice.due_date).limit(10)
    ).all()
    pending_review = (
        db.scalar(
            select(func.count()).where(
                Invoice.workspace_id == ws, Invoice.review_status == ReviewStatus.NEEDS_REVIEW.value
            )
        )
        or 0
    )
    processing = (
        db.scalar(
            select(func.count()).where(
                Document.workspace_id == ws,
                Document.extraction_status.in_(
                    [ExtractionStatus.QUEUED.value, ExtractionStatus.PROCESSING.value]
                ),
            )
        )
        or 0
    )
    activity = db.execute(
        select(AuditEvent, User.full_name, User.email)
        .outerjoin(User, User.id == AuditEvent.user_id)
        .where(AuditEvent.workspace_id == ws)
        .order_by(AuditEvent.created_at.desc())
        .limit(10)
    ).all()
    return {
        "today": today.isoformat(),
        "primary_currency": primary,
        "currencies": currencies,
        "totals": totals,
        "pending_review_count": pending_review,
        "processing_documents": processing,
        "monthly": monthly,
        "upcoming": [summary_dict(i, today, cats.get(i.category_id)) for i in upcoming],
        "overdue": [summary_dict(i, today, cats.get(i.category_id)) for i in overdue],
        "recent_activity": [
            {
                "id": str(e.id),
                "action": e.action,
                "actor": name or email or "System",
                "target_type": e.target_type,
                "target_id": e.target_id,
                "details": e.details,
                "created_at": e.created_at.isoformat(),
            }
            for e, name, email in activity
        ],
    }


def analytics(db: Session, workspace: Workspace, start: date, end: date, currency: str) -> dict[str, Any]:
    ws = workspace.id
    today = workspace_today(workspace)
    in_range = and_(Invoice.invoice_date >= start, Invoice.invoice_date <= end, Invoice.currency == currency)
    expenses = _monthly_expenses(db, ws, start, end, currency)
    payments = _monthly_payments(db, ws, start, end, currency)
    monthly = []
    for m in month_range(start, end):
        e = expenses.get((currency, m), {})
        monthly.append(
            {
                "month": m.strftime("%Y-%m"),
                "total": _m(e.get("total"), currency),
                "subtotal": _m(e.get("subtotal"), currency),
                "tax": _m(e.get("tax"), currency),
                "invoice_count": int(e.get("count", 0)),
                "paid": _m(payments.get((currency, m)), currency),
            }
        )

    supplier_rows = db.execute(
        select(
            func.max(Invoice.supplier_name), func.count(), func.coalesce(func.sum(Invoice.total_amount), 0)
        )
        .where(_confirmed(ws), in_range, Invoice.supplier_key != "")
        .group_by(Invoice.supplier_key)
        .order_by(func.sum(Invoice.total_amount).desc().nulls_last())
    ).all()
    by_supplier = [
        {"name": n, "invoice_count": c, "total": _m(t, currency)} for n, c, t in supplier_rows[:15]
    ]
    if len(supplier_rows) > 15:
        rest = supplier_rows[15:]
        by_supplier.append(
            {
                "name": f"Other ({len(rest)} suppliers)",
                "invoice_count": sum(r[1] for r in rest),
                "total": _m(sum(Decimal(r[2]) for r in rest), currency),
            }
        )

    cat_rows = db.execute(
        select(Category.name, Category.color, func.count(), func.coalesce(func.sum(Invoice.total_amount), 0))
        .select_from(Invoice)
        .outerjoin(Category, and_(Category.id == Invoice.category_id, Category.workspace_id == ws))
        .where(_confirmed(ws), in_range)
        .group_by(Category.name, Category.color)
        .order_by(func.sum(Invoice.total_amount).desc().nulls_last())
    ).all()
    by_category = [
        {
            "name": name or "Uncategorised",
            "color": color or "#94a3b8",
            "invoice_count": c,
            "total": _m(t, currency),
        }
        for name, color, c, t in cat_rows
    ]

    totals = status_totals(db, ws, today, where=in_range)
    summary = totals[0] if totals else None
    sub = db.execute(
        select(
            func.coalesce(func.sum(Invoice.subtotal), 0),
            func.coalesce(func.sum(Invoice.tax_amount), 0),
            func.coalesce(func.sum(Invoice.total_amount), 0),
            func.count().filter(Invoice.tax_amount.is_(None)),
        ).where(_confirmed(ws), in_range)
    ).one()
    rate_rows = db.execute(
        select(Invoice.id, Invoice.subtotal, Invoice.tax_amount).where(
            _confirmed(ws),
            in_range,
            Invoice.subtotal.is_not(None),
            Invoice.tax_amount.is_not(None),
            Invoice.subtotal != 0,
        )
    ).all()
    rates: dict[str, dict[str, Any]] = {}
    for _id, s, t in rate_rows:
        rate = (Decimal(t) / Decimal(s) * 100).quantize(Decimal("0.1"))
        key = f"{rate.normalize():f}%"
        bucket = rates.setdefault(key, {"rate": key, "invoice_count": 0, "net": ZERO, "tax": ZERO})
        bucket["invoice_count"] += 1
        bucket["net"] += Decimal(s)
        bucket["tax"] += Decimal(t)
    return {
        "currency": currency,
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "available_currencies": currencies_in_use(db, ws),
        "summary": summary,
        "monthly": monthly,
        "by_supplier": by_supplier,
        "by_category": by_category,
        "tax": {
            "net_total": _m(sub[0], currency),
            "tax_total": _m(sub[1], currency),
            "gross_total": _m(sub[2], currency),
            "invoices_without_tax_amount": sub[3],
            "by_effective_rate": [
                {
                    "rate": r["rate"],
                    "invoice_count": r["invoice_count"],
                    "net": _m(r["net"], currency),
                    "tax": _m(r["tax"], currency),
                }
                for r in sorted(rates.values(), key=lambda r: -r["tax"])
            ][:12],
        },
        "paid_vs_unpaid": {
            "paid": summary["paid_amount"] if summary else "0",
            "outstanding_not_overdue": _m(
                Decimal(summary["outstanding_amount"]) - Decimal(summary["overdue_amount"]) if summary else 0,
                currency,
            ),
            "overdue": summary["overdue_amount"] if summary else "0",
        },
    }
