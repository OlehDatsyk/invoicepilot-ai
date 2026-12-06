"""Payment tracking: partial payments, overpayment protection, status recalculation and edits."""

from __future__ import annotations

from datetime import date, timedelta

from tests.conftest import Account


def test_partial_payments_then_paid(account: Account) -> None:
    due = (date.today() + timedelta(days=30)).isoformat()
    inv = account.create_invoice(total_amount="120.00", invoice_date=date.today().isoformat(), due_date=due)
    body = account.pay(inv["id"], "20.00")
    assert body["payment_status"] == "partially_paid"
    assert body["amount_paid"] == "20.00"
    assert body["outstanding"] == "100.00"
    body = account.pay(inv["id"], "99.99")
    assert body["outstanding"] == "0.01"
    assert body["status"] == "partially_paid"
    body = account.pay(inv["id"], "0.01")
    assert body["payment_status"] == "paid"
    assert body["status"] == "paid"
    assert body["paid_on"] == date.today().isoformat()
    assert len(body["payments"]) == 3


def test_overpayment_and_invalid_payments_rejected(account: Account) -> None:
    inv = account.create_invoice(total_amount="50.00", subtotal="50.00", tax_amount="0.00")
    account.pay(inv["id"], "50.01", expect=422)
    account.pay(inv["id"], "0", expect=422)
    account.pay(inv["id"], "-5", expect=422)
    account.pay(inv["id"], "10.005", expect=422)  # too many decimals for GBP
    future = (date.today() + timedelta(days=10)).isoformat()
    account.pay(inv["id"], "10.00", paid_on=future, expect=422)
    account.pay(inv["id"], "50.00")
    account.pay(inv["id"], "0.01", expect=422)  # already fully paid
    assert account.post(f"/invoices/{inv['id']}/mark-paid", json={}).status_code == 409


def test_payments_require_confirmed_invoice(account: Account) -> None:
    draft = account.create_invoice(save_as_draft=True)
    assert draft["review_status"] == "needs_review"
    account.pay(draft["id"], "10.00", expect=409)


def test_mark_paid_records_remaining_balance(account: Account) -> None:
    inv = account.create_invoice(total_amount="120.00")
    account.pay(inv["id"], "20.00")
    r = account.post(f"/invoices/{inv['id']}/mark-paid", json={"method": "card", "reference": "TX-1"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["payment_status"] == "paid"
    assert body["payments"][-1]["amount"] == "100.00"
    assert body["payments"][-1]["method"] == "card"


def test_deleting_payment_recomputes_status(account: Account) -> None:
    inv = account.create_invoice(total_amount="120.00")
    body = account.pay(inv["id"], "120.00")
    assert body["payment_status"] == "paid"
    pid = body["payments"][0]["id"]
    r = account.delete(f"/invoices/{inv['id']}/payments/{pid}")
    assert r.status_code == 200, r.text
    assert r.json()["payment_status"] == "unpaid"
    assert r.json()["amount_paid"] == "0.00"
    assert r.json()["paid_on"] is None


def test_edits_cannot_break_payment_invariants(account: Account) -> None:
    inv = account.create_invoice(total_amount="120.00")
    account.pay(inv["id"], "100.00")
    assert account.patch(f"/invoices/{inv['id']}", json={"total_amount": "90.00"}).status_code == 422
    assert account.patch(f"/invoices/{inv['id']}", json={"currency": "EUR"}).status_code == 422
    assert account.post(f"/invoices/{inv['id']}/reopen").status_code == 409
    # raising the total turns a fully paid invoice back into partially paid
    inv2 = account.create_invoice(total_amount="50.00", subtotal="50.00", tax_amount="0.00")
    account.pay(inv2["id"], "50.00")
    r = account.patch(f"/invoices/{inv2['id']}", json={"total_amount": "60.00", "subtotal": "60.00"})
    assert r.status_code == 200, r.text
    assert r.json()["payment_status"] == "partially_paid"


def test_overdue_partially_paid_and_payment_list(account: Account) -> None:
    past = (date.today() - timedelta(days=40)).isoformat()
    due = (date.today() - timedelta(days=10)).isoformat()
    inv = account.create_invoice(total_amount="120.00", invoice_date=past, due_date=due)
    assert inv["status"] == "overdue"
    assert inv["days_overdue"] == 10
    body = account.pay(inv["id"], "60.00", paid_on=past)
    assert body["status"] == "overdue"  # still overdue until fully paid
    eur = account.create_invoice(currency="EUR", total_amount="10.00", subtotal="10.00", tax_amount="0.00")
    account.pay(eur["id"], "10.00")
    listing = account.get("/payments").json()
    assert listing["total"] == 2
    totals = {t["currency"]: t["total"] for t in listing["totals_by_currency"]}
    assert totals == {"EUR": "10.00", "GBP": "60.00"}
    assert account.get("/payments", params={"method": "bitcoin"}).status_code == 422


def test_zero_or_negative_total_is_settled_not_overdue(account: Account) -> None:
    past = (date.today() - timedelta(days=40)).isoformat()
    due = (date.today() - timedelta(days=10)).isoformat()
    credit = account.create_invoice(
        subtotal="-50.00", tax_amount="-10.00", total_amount="-60.00", invoice_date=past, due_date=due
    )
    assert credit["payment_status"] == "paid"
    assert credit["status"] == "paid" and credit["days_overdue"] is None
    account.pay(credit["id"], "10.00", expect=409)
    overdue = account.get("/invoices", params={"status": "overdue"}).json()
    assert credit["id"] not in [i["id"] for i in overdue["items"]]


def test_negative_total_draft_needs_acknowledgement(account: Account) -> None:
    draft = account.create_invoice(
        save_as_draft=True, subtotal="-5.00", tax_amount="-1.00", total_amount="-6.00"
    )
    assert any("credit note" in i["message"] for i in draft["review_issues"])
    assert account.post(f"/invoices/{draft['id']}/confirm", json={}).status_code == 409
    r = account.post(f"/invoices/{draft['id']}/confirm", json={"acknowledge_warnings": True})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "paid"
