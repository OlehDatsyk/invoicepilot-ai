"""Money helpers, health checks, security headers and request limits."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from app.services import money
from app.services.redaction import redact_text
from tests.conftest import Account


def test_parse_amount_formats() -> None:
    assert money.parse_amount("£1,234.50") == Decimal("1234.50")
    assert money.parse_amount("1.234,50 EUR") == Decimal("1234.50")
    assert money.parse_amount("1 234,5") == Decimal("1234.5")
    assert money.parse_amount("(120.00)") == Decimal("-120.00")
    assert money.parse_amount("12,50") == Decimal("12.50")
    assert money.parse_amount("1,234") == Decimal("1234")
    assert money.parse_amount("n/a") is None
    assert money.parse_amount("") is None
    assert money.parse_amount(True) is None
    assert money.parse_amount("9" * 30) is None


def test_quantize_and_exponents() -> None:
    assert money.exponent("JPY") == 0 and money.exponent("KWD") == 3 and money.exponent("GBP") == 2
    assert money.quantize(Decimal("2.675"), "GBP") == Decimal("2.68")  # half-up, no float error
    assert money.has_excess_precision(Decimal("1.001"), "GBP")
    assert not money.has_excess_precision(Decimal("1.001"), "KWD")


def test_detect_currency_is_conservative() -> None:
    assert money.detect_currency("Total £20") == "GBP"
    assert money.detect_currency("Total $20") is None  # $ is ambiguous
    assert money.detect_currency("Total USD 20") == "USD"
    assert money.detect_currency("USD 20 or EUR 18") is None


def test_redaction_hides_secrets() -> None:
    text = redact_text("key sk-ant-api03-abcdefghijklmnop and Bearer abc.def.ghi")
    assert "abcdefghijklmnop" not in text
    assert "abc.def.ghi" not in text
    url = redact_text("connect postgresql+psycopg://invoicepilot:s3cr3t-pw@db.example.com:5432/x failed")
    assert "s3cr3t-pw" not in url and "db.example.com" in url


def test_health_and_readiness(client: TestClient) -> None:
    assert client.get("/api/health").json()["status"] == "ok"
    ready = client.get("/api/health/ready")
    assert ready.status_code == 200, ready.text
    checks = ready.json()["checks"]
    assert checks["database"] == "ok"
    assert "extraction" in checks
    assert "api_key" not in ready.text.lower()


def test_security_headers(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "strict-origin" in r.headers["referrer-policy"]
    assert "content-security-policy" in r.headers


def test_oversized_json_body_rejected(account: Account) -> None:
    r = account.client.post(
        account.url("/invoices"),
        headers={**account.headers, "content-type": "application/json"},
        content=b'{"notes": "' + b"a" * (2 * 1024 * 1024) + b'"}',
    )
    assert r.status_code == 413


def test_unknown_routes_and_methods(client: TestClient) -> None:
    assert client.get("/api/does-not-exist").status_code == 404
    assert client.get("/docs").status_code in (200, 404)


def test_spa_is_served_for_get_and_head(tmp_path: Path, settings_env: Callable[..., None]) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>InvoicePilot</title>", encoding="utf-8")
    (tmp_path / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path.parent / "secret.txt").write_text("outside dist", encoding="utf-8")
    settings_env(FRONTEND_DIST=str(tmp_path))
    from app.main import create_app

    with TestClient(create_app()) as c:
        assert "InvoicePilot" in c.get("/app/invoices").text
        assert c.head("/").status_code == 200
        assert c.get("/favicon.svg").text == "<svg/>"
        assert "outside dist" not in c.get("/..%2Fsecret.txt").text
        r = c.get("/api/does-not-exist")
        assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")
