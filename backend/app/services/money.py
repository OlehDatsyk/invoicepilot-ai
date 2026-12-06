"""Currency and decimal helpers. Money never touches binary floating point.

Amounts are quantised to the currency's minor unit (ISO 4217 exponent) with ROUND_HALF_UP. Totals are
only ever summed within a single currency - the application never converts or mixes currencies.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

# ISO 4217 codes accepted by the application, with their minor-unit exponent (default 2).
ZERO_DECIMAL = {
    "BIF",
    "CLP",
    "DJF",
    "GNF",
    "ISK",
    "JPY",
    "KMF",
    "KRW",
    "PYG",
    "RWF",
    "UGX",
    "VND",
    "VUV",
    "XAF",
    "XOF",
    "XPF",
}
THREE_DECIMAL = {"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"}
CURRENCIES = sorted(
    {
        "AED",
        "ARS",
        "AUD",
        "BAM",
        "BDT",
        "BGN",
        "BRL",
        "CAD",
        "CHF",
        "CNY",
        "COP",
        "CZK",
        "DKK",
        "EGP",
        "EUR",
        "GBP",
        "GEL",
        "HKD",
        "HUF",
        "IDR",
        "ILS",
        "INR",
        "KES",
        "KZT",
        "MAD",
        "MDL",
        "MXN",
        "MYR",
        "NGN",
        "NOK",
        "NZD",
        "PEN",
        "PHP",
        "PKR",
        "PLN",
        "QAR",
        "RON",
        "RSD",
        "SAR",
        "SEK",
        "SGD",
        "THB",
        "TRY",
        "TWD",
        "UAH",
        "USD",
        "UYU",
        "ZAR",
    }
    | ZERO_DECIMAL
    | THREE_DECIMAL
)
CURRENCY_SET = frozenset(CURRENCIES)

# Unambiguous symbols only. "$" is used by many currencies, so it maps to nothing and needs a code.
SYMBOLS = {
    "£": "GBP",
    "€": "EUR",
    "¥": None,
    "$": None,
    "₴": "UAH",
    "₹": "INR",
    "zł": "PLN",
    "₩": "KRW",
    "₺": "TRY",
}

MAX_ABS = Decimal("999999999999999")  # fits NUMERIC(18,3)


def is_currency(code: str | None) -> bool:
    return bool(code) and code.upper() in CURRENCY_SET  # type: ignore[union-attr]


def exponent(currency: str) -> int:
    c = currency.upper()
    if c in ZERO_DECIMAL:
        return 0
    if c in THREE_DECIMAL:
        return 3
    return 2


def quantum(currency: str) -> Decimal:
    return Decimal(1).scaleb(-exponent(currency))


def quantize(value: Decimal, currency: str) -> Decimal:
    return value.quantize(quantum(currency), rounding=ROUND_HALF_UP)


def has_excess_precision(value: Decimal, currency: str) -> bool:
    """True if ``value`` has more decimal places than the currency allows (e.g. 10.005 GBP)."""
    return quantize(value, currency) != value


def tolerance(currency: str) -> Decimal:
    """Rounding tolerance used when checking subtotal + tax == total (one minor unit)."""
    return quantum(currency)


def fmt(value: Decimal | None, currency: str) -> str | None:
    if value is None:
        return None
    return str(quantize(value, currency))


_NUMBER = re.compile(r"[-+]?\(?\d[\d\s.,']*\)?")


def parse_amount(raw: object) -> Decimal | None:
    """Parse an amount from text such as "£1,234.50", "1.234,50 EUR", "(120.00)" or "1 234,5".

    Returns None if the value is missing or ambiguous. Never guesses: a string with no digits, or with
    separators that cannot be interpreted, yields None.
    """
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return Decimal(raw)
    if isinstance(raw, float):
        return Decimal(str(raw))
    if isinstance(raw, Decimal):
        return raw
    text = str(raw).strip()
    if not text:
        return None
    match = _NUMBER.search(text)
    if not match:
        return None
    token = match.group(0).strip()
    negative = token.startswith("-") or (token.startswith("(") and token.endswith(")"))
    token = token.strip("()+-").replace(" ", "").replace("'", "").replace("\u00a0", "")
    if not token:
        return None
    last_dot, last_comma = token.rfind("."), token.rfind(",")
    if last_dot >= 0 and last_comma >= 0:
        decimal_sep = "." if last_dot > last_comma else ","
        thousands = "," if decimal_sep == "." else "."
        token = token.replace(thousands, "").replace(decimal_sep, ".")
    elif last_comma >= 0:
        parts = token.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            token = token.replace(",", ".")  # "12,50" -> decimal comma
        else:
            token = token.replace(",", "")  # "1,234" / "1,234,567" -> thousands separators
    elif token.count(".") > 1:
        token = token.replace(".", "")
    try:
        value = Decimal(token)
    except InvalidOperation:
        return None
    if not value.is_finite() or abs(value) > MAX_ABS:
        return None
    return -value if negative else value


def detect_currency(text: str) -> str | None:
    """Find an explicit ISO code first, then an unambiguous symbol. Returns None when unsure."""
    codes = {c for c in re.findall(r"\b([A-Z]{3})\b", text) if c in CURRENCY_SET}
    if len(codes) == 1:
        return codes.pop()
    if len(codes) > 1:
        return None
    found = {SYMBOLS[s] for s in SYMBOLS if s in text and SYMBOLS[s]}
    if len(found) == 1:
        return found.pop()
    return None
