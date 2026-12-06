"""Invoice CRUD, validation, review/confirmation, search, filters and sorting."""

from __future__ import annotations

from datetime import date, timedelta

from tests.conftest import Account


def test_create_confirmed_invoice_and_read_back(account: Account) -> None:
    inv = account.create_invoice(
        invoice_number="INV-001",
        supplier_name="Acme Office Ltd",
        supplier_email="accounts@acme.example",
        line_items=[
            {"description": "Paper", "quantity": "10", "unit_price": "5", "amount": "50.00"},
            {"description": "Toner", "quantity": "1", "unit_price": "50", "amount": "50.00"},
        ],
    )
    assert inv["review_status"] == "confirmed"
    assert inv["total_amount"] == "120.00"
    assert inv["outstanding"] == "120.00"
    assert inv["totals_check"] == "ok"
    assert inv["line_items_check"] == "ok"
    assert inv["field_sources"]["supplier_name"] == "manual"
    assert len(inv["line_items"]) == 2
    again = account.invoice(inv["id"])
    assert again["invoice_number"] == "INV-001"
    assert again["supplier_email"] == "accounts@acme.example"


def test_amounts_are_exact_decimals_not_floats(account: Account) -> None:
    inv = account.create_invoice(subtotal="0.10", tax_amount="0.20", total_amount="0.30")
    assert inv["total_amount"] == "0.30"
    assert inv["totals_check"] == "ok"  # 0.1 + 0.2 == 0.3 exactly


def test_currency_minor_units_are_enforced(account: Account) -> None:
    # JPY has no minor unit, KWD has three decimals.
    jpy = account.create_invoice(currency="JPY", subtotal="1000", tax_amount="100", total_amount="1100")
    assert jpy["total_amount"] == "1100"
    account.create_invoice(currency="JPY", subtotal=None, tax_amount=None, total_amount="1100.50", expect=422)
    kwd = account.create_invoice(currency="KWD", subtotal="10.125", tax_amount="0.000", total_amount="10.125")
    assert kwd["total_amount"] == "10.125"
    account.create_invoice(currency="GBP", total_amount="10.005", subtotal=None, tax_amount=None, expect=422)


def test_unknown_currency_is_rejected(account: Account) -> None:
    r = account.post(
        "/invoices",
        json={"supplier_name": "X", "invoice_date": "2026-01-01", "currency": "ABC", "total_amount": "1"},
    )
    assert r.status_code == 422


def test_missing_required_fields_need_a_draft(account: Account) -> None:
    r = account.post("/invoices", json={"supplier_name": "Acme"})
    assert r.status_code == 422
    assert "total amount" in r.json()["detail"]
    draft = account.create_invoice(total_amount=None, subtotal=None, tax_amount=None, save_as_draft=True)
    assert draft["review_status"] == "needs_review"
    assert draft["status"] == "pending_review"
    kinds = {(i["field"], i["kind"]) for i in draft["review_issues"]}
    assert ("total_amount", "missing") in kinds


def test_confirm_flow_blocks_missing_and_requires_acknowledgement(account: Account) -> None:
    draft = account.create_invoice(
        total_amount=None, subtotal="100.00", tax_amount="20.00", save_as_draft=True
    )
    r = account.post(f"/invoices/{draft['id']}/confirm", json={})
    assert r.status_code == 422
    assert r.json()["detail"]["issues"][0]["field"] == "total_amount"

    # totals that do not add up need an explicit acknowledgement
    account.patch(f"/invoices/{draft['id']}", json={"total_amount": "125.00"})
    r = account.post(f"/invoices/{draft['id']}/confirm", json={})
    assert r.status_code == 409
    assert any(i["kind"] == "inconsistent" for i in r.json()["detail"]["issues"])
    r = account.post(f"/invoices/{draft['id']}/confirm", json={"acknowledge_warnings": True})
    assert r.status_code == 200, r.text
    assert r.json()["review_status"] == "confirmed"
    assert account.post(f"/invoices/{draft['id']}/confirm", json={}).status_code == 409


def test_due_date_before_invoice_date_rejected_when_confirming(account: Account) -> None:
    account.create_invoice(invoice_date="2026-10-10", due_date="2026-10-01", expect=422)


def test_update_marks_provenance_and_reopen(account: Account) -> None:
    inv = account.create_invoice()
    r = account.patch(
        f"/invoices/{inv['id']}", json={"notes": "Checked by finance", "supplier_name": "Acme Two Ltd"}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["notes"] == "Checked by finance"
    assert body["supplier_name"] == "Acme Two Ltd"
    # confirmed invoices cannot lose required fields
    assert account.patch(f"/invoices/{inv['id']}", json={"total_amount": None}).status_code == 422
    r = account.post(f"/invoices/{inv['id']}/reopen")
    assert r.status_code == 200
    assert r.json()["review_status"] == "needs_review"


def test_delete_invoice_keeps_documents_by_default(account: Account) -> None:
    from tests.conftest import make_pdf

    inv = account.create_invoice()
    doc = account.upload(make_pdf(), invoice_id=inv["id"], extract=False).json()["document"]
    assert account.delete(f"/invoices/{inv['id']}").status_code == 204
    assert account.get(f"/invoices/{inv['id']}").status_code == 404
    kept = account.get(f"/documents/{doc['id']}")
    assert kept.status_code == 200
    assert kept.json()["invoice_id"] is None


def test_search_filter_sort_and_pagination(account: Account) -> None:
    today = date.today()
    a = account.create_invoice(
        invoice_number="A-100",
        supplier_name="Alpha Cleaning",
        total_amount="50.00",
        subtotal="50.00",
        tax_amount="0.00",
        invoice_date=(today - timedelta(days=60)).isoformat(),
        due_date=(today - timedelta(days=30)).isoformat(),
    )
    b = account.create_invoice(
        invoice_number="B-200",
        supplier_name="Beta Software Ltd",
        total_amount="300.00",
        subtotal="250.00",
        tax_amount="50.00",
        invoice_date=(today - timedelta(days=5)).isoformat(),
        due_date=(today + timedelta(days=25)).isoformat(),
    )
    c = account.create_invoice(
        invoice_number="C-300",
        supplier_name="Gamma GmbH",
        currency="EUR",
        total_amount="80.00",
        subtotal="80.00",
        tax_amount="0.00",
        invoice_date=(today - timedelta(days=10)).isoformat(),
        due_date=(today + timedelta(days=20)).isoformat(),
    )
    account.create_invoice(
        supplier_name="Draft Supplier", total_amount=None, subtotal=None, tax_amount=None, save_as_draft=True
    )

    def ids(**params: object) -> list[str]:
        r = account.get("/invoices", params=params)
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()["items"]]

    assert ids(q="beta") == [b["id"]]
    assert ids(q="100%") == []  # LIKE wildcards are escaped
    assert ids(supplier="beta software limited") == [b["id"]]
    assert ids(status="overdue") == [a["id"]]
    assert set(ids(status="unpaid")) == {b["id"], c["id"]}
    assert len(ids(status="pending_review")) == 1
    assert ids(currency="EUR") == [c["id"]]
    assert ids(min_amount="100") == [b["id"]]
    assert ids(sort="total_amount", order="desc", status="confirmed") == [b["id"], c["id"], a["id"]]
    assert ids(sort="supplier_name", order="asc", status="confirmed") == [a["id"], b["id"], c["id"]]
    page = account.get("/invoices", params={"page_size": 2, "page": 2, "status": "confirmed"}).json()
    assert page["total"] == 3 and len(page["items"]) == 1

    totals = {t["currency"]: t for t in account.get("/invoices").json()["totals_by_currency"]}
    assert totals["GBP"]["total"] == "350.00"  # drafts and other currencies are never mixed in
    assert totals["EUR"]["total"] == "80.00"
    assert account.get("/invoices", params={"sort": "drop table"}).status_code == 422
    assert (
        account.get("/invoices", params={"date_from": "2026-05-01", "date_to": "2026-04-01"}).status_code
        == 422
    )


def test_overdue_uses_workspace_timezone(account: Account) -> None:
    from app.models import Invoice
    from app.services.invoices import effective_status

    inv = Invoice(review_status="confirmed", payment_status="unpaid", due_date=date(2026, 1, 10))
    assert effective_status(inv, date(2026, 1, 10)) == "unpaid"  # due today is not overdue
    assert effective_status(inv, date(2026, 1, 11)) == "overdue"

    r = account.client.patch(
        f"/api/workspaces/{account.workspace_id}",
        headers=account.headers,
        json={"timezone": "Pacific/Kiritimati"},
    )
    assert r.status_code == 200, r.text
    assert (
        account.client.patch(
            f"/api/workspaces/{account.workspace_id}", headers=account.headers, json={"timezone": "Mars/Base"}
        ).status_code
        == 422
    )


def test_categories_and_suppliers(account: Account) -> None:
    cat = account.post("/categories", json={"name": "Marketing"})
    assert cat.status_code == 201, cat.text
    assert account.post("/categories", json={"name": "marketing"}).status_code == 409
    inv = account.create_invoice(category_id=cat.json()["id"], supplier_name="Rail Co Ltd")
    assert inv["category_name"] == "Marketing"
    assert account.get("/invoices", params={"category_id": cat.json()["id"]}).json()["total"] == 1
    suppliers = account.get("/suppliers").json()
    assert suppliers[0]["name"] == "Rail Co Ltd"
