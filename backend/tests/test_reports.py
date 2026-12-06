"""Dashboard, analytics and exports are computed from real, confirmed records only."""

from __future__ import annotations

import csv
import io
from datetime import date, timedelta

from tests.conftest import Account


def _seed(account: Account) -> dict[str, dict]:  # type: ignore[type-arg]
    today = date.today()
    d = lambda n: (today - timedelta(days=n)).isoformat()  # noqa: E731
    cats = {c["name"]: c["id"] for c in account.get("/categories").json()}
    a = account.create_invoice(
        supplier_name="Alpha Hosting",
        total_amount="120.00",
        subtotal="100.00",
        tax_amount="20.00",
        invoice_date=d(40),
        due_date=d(10),
        category_id=cats["Software & subscriptions"],
    )
    b = account.create_invoice(
        supplier_name="Beta Office",
        total_amount="60.00",
        subtotal="50.00",
        tax_amount="10.00",
        invoice_date=d(5),
        due_date=(today + timedelta(days=10)).isoformat(),
    )
    c = account.create_invoice(
        supplier_name="Gamma GmbH",
        currency="EUR",
        total_amount="200.00",
        subtotal="200.00",
        tax_amount="0.00",
        invoice_date=d(3),
        due_date=(today + timedelta(days=40)).isoformat(),
    )
    account.create_invoice(
        supplier_name="Draft Only", total_amount="999.00", subtotal=None, tax_amount=None, save_as_draft=True
    )
    account.pay(b["id"], "60.00")
    account.pay(a["id"], "20.00")
    return {"a": a, "b": b, "c": c}


def test_dashboard_totals_per_currency_exclude_drafts(account: Account) -> None:
    _seed(account)
    dash = account.get("/dashboard").json()
    totals = {t["currency"]: t for t in dash["totals"]}
    assert set(totals) == {"GBP", "EUR"}  # never converted or mixed
    gbp = totals["GBP"]
    assert gbp["invoice_count"] == 2
    assert gbp["total_value"] == "180.00"
    assert gbp["paid_amount"] == "80.00"
    assert gbp["outstanding_amount"] == "100.00"
    assert gbp["overdue_amount"] == "100.00"
    assert gbp["overdue_count"] == 1 and gbp["paid_count"] == 1
    assert totals["EUR"]["total_value"] == "200.00"
    assert dash["pending_review_count"] == 1
    assert [i["supplier_name"] for i in dash["overdue"]] == ["Alpha Hosting"]
    assert "Gamma GmbH" not in [i["supplier_name"] for i in dash["upcoming"]]  # due in 40 days
    assert len(dash["monthly"]) == 12
    assert sum(row.get("GBP", 0) for row in dash["monthly"]) == 180.0
    assert dash["recent_activity"]


def test_empty_workspace_dashboard(account: Account) -> None:
    dash = account.get("/dashboard").json()
    assert dash["totals"] == []
    assert dash["pending_review_count"] == 0
    assert all(set(row) == {"month"} for row in dash["monthly"])


def test_analytics_by_supplier_category_tax(account: Account) -> None:
    _seed(account)
    data = account.get("/analytics", params={"currency": "GBP"}).json()
    assert data["currency"] == "GBP"
    assert set(data["available_currencies"]) == {"GBP", "EUR"}
    suppliers = {s["name"]: s["total"] for s in data["by_supplier"]}
    assert suppliers == {"Alpha Hosting": "120.00", "Beta Office": "60.00"}
    cats = {c["name"]: c["total"] for c in data["by_category"]}
    assert cats["Software & subscriptions"] == "120.00"
    assert cats["Uncategorised"] == "60.00"
    assert data["tax"]["tax_total"] == "30.00"
    assert data["tax"]["net_total"] == "150.00"
    rates = {r["rate"] for r in data["tax"]["by_effective_rate"]}
    assert "20" in {str(r).rstrip("0").rstrip(".") for r in rates} or any("20" in str(r) for r in rates)
    assert data["paid_vs_unpaid"]["paid"] == "80.00"
    assert data["paid_vs_unpaid"]["overdue"] == "100.00"
    eur = account.get("/analytics", params={"currency": "EUR"}).json()
    assert {s["name"] for s in eur["by_supplier"]} == {"Gamma GmbH"}
    assert account.get("/analytics", params={"currency": "ABC"}).status_code == 422
    assert (
        account.get("/analytics", params={"date_from": "2020-01-01", "date_to": "2026-12-01"}).status_code
        == 422
    )


def test_invoice_csv_export(account: Account) -> None:
    _seed(account)
    account.create_invoice(
        supplier_name='=HYPERLINK("http://evil")',
        notes="+cmd|' /C calc'!A0",
        total_amount="5.00",
        subtotal="5.00",
        tax_amount="0.00",
    )
    r = account.get("/exports/invoices.csv")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8")
    assert text.startswith("﻿")
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    assert len(rows) == 4  # drafts excluded by default
    evil = next(r for r in rows if "HYPERLINK" in r["supplier_name"])
    assert evil["supplier_name"].startswith("'=")
    assert evil["notes"].startswith("'+")
    alpha = next(r for r in rows if r["supplier_name"] == "Alpha Hosting")
    assert (
        alpha["total_amount"] == "120.00"
        and alpha["outstanding"] == "100.00"
        and alpha["status"] == "overdue"
    )
    # filters apply to exports exactly like the list
    eur = list(
        csv.DictReader(
            io.StringIO(
                account.get("/exports/invoices.csv", params={"currency": "EUR"}).content.decode().lstrip("﻿")
            )
        )
    )
    assert [r["supplier_name"] for r in eur] == ["Gamma GmbH"]
    with_drafts = account.get("/exports/invoices.csv", params={"include_drafts": True}).content.decode()
    assert "Draft Only" in with_drafts


def test_payments_csv_and_pdf_report(account: Account) -> None:
    _seed(account)
    pay = account.get("/exports/payments.csv")
    rows = list(csv.DictReader(io.StringIO(pay.content.decode().lstrip("﻿"))))
    assert sorted(r["amount"] for r in rows) == ["20.00", "60.00"]
    pdf = account.get("/exports/report.pdf", params={"currency": "GBP"})
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")
    activity = [e["action"] for e in account.get("/activity").json()["items"]]
    assert "export.report_pdf" in activity and "export.payments_csv" in activity


def test_csv_safe_leaves_numbers_alone() -> None:
    from app.routers.reports import csv_safe

    assert csv_safe("-12.50") == "-12.50"
    assert csv_safe("=1+1") == "'=1+1"
    assert csv_safe("@SUM(A1)") == "'@SUM(A1)"
    assert csv_safe(None) == ""
