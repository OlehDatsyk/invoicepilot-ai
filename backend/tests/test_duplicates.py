"""Possible-duplicate warnings and the false-positive guards."""

from __future__ import annotations

from app.services.invoices import invoice_number_key, supplier_key
from tests.conftest import Account, make_pdf


def _reasons(account: Account, invoice_id: str) -> dict[str, list[str]]:
    r = account.get(f"/invoices/{invoice_id}/duplicates")
    assert r.status_code == 200, r.text
    return {d["invoice_id"]: d["reasons"] for d in r.json()}


def test_normalisation_keys() -> None:
    assert supplier_key("ACME Ltd.") == supplier_key("Acme Limited") == supplier_key("acme")
    assert supplier_key("Café Müller GmbH") == supplier_key("cafe muller")
    assert supplier_key("ТОВ Ромашка") != ""  # non-Latin names are kept, not dropped
    assert invoice_number_key("INV-001") == invoice_number_key("inv 0001") == invoice_number_key("INV1")
    assert invoice_number_key("INV-001") != invoice_number_key("INV-010")


def test_same_supplier_and_number_is_flagged(account: Account) -> None:
    a = account.create_invoice(supplier_name="Acme Ltd", invoice_number="INV-001", total_amount="120.00")
    b = account.create_invoice(
        supplier_name="ACME Limited",
        invoice_number="inv 0001",
        total_amount="99.00",
        subtotal="99.00",
        tax_amount="0.00",
    )
    assert _reasons(account, b["id"]) == {a["id"]: ["same_number"]}
    detail = account.invoice(b["id"])
    assert detail["possible_duplicates"][0]["confidence"] == "high"


def test_same_amount_and_date_and_near_date(account: Account) -> None:
    a = account.create_invoice(
        supplier_name="Cloud Hosting", invoice_number=None, invoice_date="2026-10-01", due_date=None
    )
    b = account.create_invoice(
        supplier_name="Cloud Hosting", invoice_number=None, invoice_date="2026-10-01", due_date=None
    )
    c = account.create_invoice(
        supplier_name="Cloud Hosting", invoice_number=None, invoice_date="2026-10-05", due_date=None
    )
    reasons = _reasons(account, b["id"])
    assert reasons[a["id"]] == ["same_amount_and_date"]
    assert reasons[c["id"]] == ["same_amount_near_date"]


def test_false_positive_guards(account: Account) -> None:
    # Different suppliers using the same invoice number are not duplicates.
    a = account.create_invoice(supplier_name="Alpha Ltd", invoice_number="1001")
    account.create_invoice(supplier_name="Beta Ltd", invoice_number="1001")
    assert _reasons(account, a["id"]) == {}
    # A monthly subscription (same supplier and amount, a month apart, different numbers) is not flagged.
    s1 = account.create_invoice(
        supplier_name="SaaS Co", invoice_number="S-1", invoice_date="2026-09-01", due_date=None
    )
    account.create_invoice(
        supplier_name="SaaS Co", invoice_number="S-2", invoice_date="2026-10-01", due_date=None
    )
    assert _reasons(account, s1["id"]) == {}
    # Same amount within a week but with different invoice numbers is also not flagged.
    w1 = account.create_invoice(
        supplier_name="Weekly Ltd", invoice_number="W-1", invoice_date="2026-10-01", due_date=None
    )
    account.create_invoice(
        supplier_name="Weekly Ltd", invoice_number="W-2", invoice_date="2026-10-03", due_date=None
    )
    assert _reasons(account, w1["id"]) == {}


def test_same_file_uploaded_twice(account: Account) -> None:
    pdf = make_pdf(["identical invoice"])
    first = account.upload(pdf, extract=False).json()
    second = account.upload(pdf, extract=False).json()
    assert second["duplicate_files"][0]["document_id"] == first["document"]["id"]
    assert _reasons(account, second["invoice_id"]) == {first["invoice_id"]: ["same_document"]}


def test_dismissal_is_remembered(account: Account) -> None:
    a = account.create_invoice(supplier_name="Acme", invoice_number="9")
    b = account.create_invoice(supplier_name="Acme", invoice_number="9")
    assert account.post(f"/invoices/{b['id']}/duplicates/{a['id']}/dismiss").status_code == 204
    assert _reasons(account, b["id"]) == {}
    assert _reasons(account, a["id"]) == {}  # symmetric
    r = account.get(f"/invoices/{b['id']}/duplicates", params={"include_dismissed": True}).json()
    assert r[0]["dismissed"] is True
    assert account.post(f"/invoices/{b['id']}/duplicates/{b['id']}/dismiss").status_code == 422
    # duplicates never block saving or confirming
    assert account.invoice(b["id"])["review_status"] == "confirmed"
