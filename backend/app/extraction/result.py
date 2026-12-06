"""Validation of extraction output.

Whatever a provider returns (an AI model or the local text reader) is treated as untrusted: it is parsed
into a fixed shape, every value is type-checked and length-limited, unknown keys are dropped, and values that
cannot be parsed become ``null`` - they are never repaired by guessing. Cross-field checks lower the
confidence of figures that do not add up so the user reviews them.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

from app.services import money

FIELDS = (
    "supplier_name",
    "supplier_email",
    "supplier_phone",
    "supplier_address",
    "supplier_tax_id",
    "invoice_number",
    "invoice_date",
    "due_date",
    "currency",
    "subtotal",
    "tax_amount",
    "total_amount",
    "payment_reference",
)
TEXT_LIMITS = {
    "supplier_name": 200,
    "supplier_email": 320,
    "supplier_phone": 60,
    "supplier_address": 1000,
    "supplier_tax_id": 64,
    "invoice_number": 100,
    "payment_reference": 140,
}
DATE_FIELDS = ("invoice_date", "due_date")
AMOUNT_FIELDS = ("subtotal", "tax_amount", "total_amount")
REQUIRED_FOR_CONFIRMATION = ("supplier_name", "invoice_date", "currency", "total_amount")
MAX_LINE_ITEMS = 200
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[A-Za-z]{2,63}$")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(value: Any, limit: int) -> str | None:
    if value is None or isinstance(value, bool | dict | list):
        return None
    text = _CONTROL.sub("", str(value)).strip()
    if not text or text.lower() in {"null", "none", "n/a", "unknown"}:
        return None
    return text[:limit]


def parse_iso_date(value: Any) -> date | None:
    text = clean_text(value, 20)
    if not text or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return None
    try:
        d = date.fromisoformat(text)
    except ValueError:
        return None
    return d if 1990 <= d.year <= 2100 else None


def _confidence(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        c = float(value)
    except ValueError:
        return None
    if c != c:  # NaN
        return None
    if c > 1 and c <= 100:  # some models answer in percent
        c = c / 100
    return round(min(1.0, max(0.0, c)), 3)


def _cap(fields: dict[str, dict[str, Any]], name: str, cap: float) -> None:
    item = fields.get(name)
    if item and item["value"] is not None:
        item["confidence"] = min(item["confidence"] if item["confidence"] is not None else cap, cap)


def validate_extraction(raw: Any, provider: str) -> dict[str, Any]:
    """Return a clean, JSON-serialisable extraction result."""
    raw = raw if isinstance(raw, dict) else {}
    raw_fields = raw.get("fields") if isinstance(raw.get("fields"), dict) else {}
    warnings: list[str] = []
    fields: dict[str, dict[str, Any]] = {}

    for name in FIELDS:
        entry = raw_fields.get(name)
        if not isinstance(entry, dict):
            entry = {"value": entry, "confidence": None}
        raw_value = entry.get("value")
        conf = _confidence(entry.get("confidence"))
        value: Any = None
        if name in DATE_FIELDS:
            d = parse_iso_date(raw_value)
            if raw_value not in (None, "") and d is None:
                warnings.append(f"{name}: could not read a valid date from {str(raw_value)[:40]!r}")
            value = d.isoformat() if d else None
        elif name in AMOUNT_FIELDS:
            amount = money.parse_amount(raw_value) if raw_value not in (None, "") else None
            if raw_value not in (None, "") and amount is None:
                warnings.append(f"{name}: could not read an amount from {str(raw_value)[:40]!r}")
            value = str(amount) if amount is not None else None
        elif name == "currency":
            code = clean_text(raw_value, 10)
            code = code.upper() if code else None
            if code and not money.is_currency(code):
                warnings.append(f"currency: {code[:10]!r} is not a supported ISO 4217 code")
                code = None
            value = code
        elif name == "supplier_email":
            email = clean_text(raw_value, TEXT_LIMITS[name])
            if email and not _EMAIL.match(email):
                warnings.append("supplier_email: not a valid email address")
                email = None
            value = email
        else:
            value = clean_text(raw_value, TEXT_LIMITS[name])
        fields[name] = {"value": value, "confidence": conf if value is not None else None}

    line_items: list[dict[str, Any]] = []
    raw_items = raw.get("line_items") if isinstance(raw.get("line_items"), list) else []
    if len(raw_items) > MAX_LINE_ITEMS:
        warnings.append(f"Only the first {MAX_LINE_ITEMS} line items were kept")
    for item in raw_items[:MAX_LINE_ITEMS]:
        if not isinstance(item, dict):
            continue
        parsed = {
            "description": clean_text(item.get("description"), 1000) or "",
            "quantity": money.parse_amount(item.get("quantity")),
            "unit_price": money.parse_amount(item.get("unit_price")),
            "amount": money.parse_amount(item.get("amount")),
            "tax_rate": money.parse_amount(str(item.get("tax_rate") or "").replace("%", "") or None),
            "confidence": _confidence(item.get("confidence")),
        }
        if not parsed["description"] and parsed["amount"] is None:
            continue
        line_items.append({k: (str(v) if isinstance(v, Decimal) else v) for k, v in parsed.items()})

    for w in raw.get("warnings") if isinstance(raw.get("warnings"), list) else []:
        text = clean_text(w, 300)
        if text:
            warnings.append(text)

    # ---- consistency checks (figures are only flagged, never corrected)
    currency = fields["currency"]["value"]
    tol = money.tolerance(currency) if currency else Decimal("0.01")
    sub = _dec(fields["subtotal"]["value"])
    tax = _dec(fields["tax_amount"]["value"])
    total = _dec(fields["total_amount"]["value"])
    if sub is not None and tax is not None and total is not None and abs(sub + tax - total) > tol:
        warnings.append("Subtotal + tax does not equal the total; check the amounts.")
        for name in AMOUNT_FIELDS:
            _cap(fields, name, 0.5)
    amounts = [_dec(i["amount"]) for i in line_items]
    if line_items and all(a is not None for a in amounts):
        items_sum = sum((a for a in amounts if a is not None), Decimal(0))
        targets = [t for t in (sub, total) if t is not None]
        if targets and all(abs(items_sum - t) > tol * max(1, len(line_items)) for t in targets):
            warnings.append("Line items do not add up to the subtotal or total; check them.")
            _cap(fields, "subtotal", 0.6)
            for i in line_items:
                i["confidence"] = min(i["confidence"] if i["confidence"] is not None else 0.6, 0.6)
    if currency and total is not None and money.has_excess_precision(total, currency):
        warnings.append(f"Total has more decimal places than {currency} allows.")
        _cap(fields, "total_amount", 0.5)
    inv_d = parse_iso_date(fields["invoice_date"]["value"])
    due_d = parse_iso_date(fields["due_date"]["value"])
    if inv_d and due_d and due_d < inv_d:
        warnings.append("The due date is before the invoice date.")
        _cap(fields, "due_date", 0.5)
    if total is not None and total < 0:
        warnings.append("The total is negative (credit note?). Check before confirming.")
        _cap(fields, "total_amount", 0.6)

    return {
        "provider": provider,
        "fields": fields,
        "line_items": line_items,
        "warnings": _dedupe(warnings)[:50],
    }


def _dec(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for i in items:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out
