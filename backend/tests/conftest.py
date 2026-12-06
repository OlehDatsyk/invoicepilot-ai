"""Test fixtures. Tests run against a real PostgreSQL database (TEST_DATABASE_URL) and never call paid AI or
OCR APIs: the Anthropic client is replaced by a scripted fake and OpenAI/Gemini HTTP goes through
``httpx.MockTransport``. The AI keys below are dummy strings that are only ever sent to those fakes."""

from __future__ import annotations

import io
import os
import uuid
from collections.abc import Callable, Iterator
from datetime import date
from typing import Any

import pytest

TEST_DB = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://invoicepilot:invoicepilot@127.0.0.1:5462/invoicepilot_test"
)
os.environ.update(
    {
        "APP_ENV": "test",
        "DATABASE_URL": TEST_DB,
        "EMBEDDED_WORKER": "false",
        "JWT_SECRET_KEY": "test-secret-key-that-is-long-enough-for-hs256-0123456789",
        "OPENAI_API_KEY": "",
        "ANTHROPIC_API_KEY": "",
        "GEMINI_API_KEY": "",
        "EXTRACTION_PROVIDER": "auto",
        "STORAGE_BACKEND": "database",
        "MALWARE_SCANNER": "none",
        "EXTRACTION_RETRY_SECONDS": "0",
        "SMTP_HOST": "",
        "FRONTEND_DIST": "",
    }
)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.ratelimit import limiter  # noqa: E402


def _ensure_database() -> None:
    url = make_url(TEST_DB)
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": url.database})
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def database() -> Iterator[None]:
    get_settings.cache_clear()
    _ensure_database()
    from alembic import command
    from alembic.config import Config

    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(here, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(here, "alembic"))
    cfg.attributes["skip_logging"] = True
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def clean_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    from app import models
    from app.db import get_engine
    from app.extraction import providers
    from app.services import malware, storage

    tables = ", ".join(t.name for t in models.Base.metadata.sorted_tables)
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} CASCADE"))
    limiter.reset()
    get_settings.cache_clear()
    providers.set_http_transport(None)
    monkeypatch.setattr(providers, "_sleep", lambda _s: None)
    monkeypatch.setattr(providers, "anthropic_client_factory", _forbidden_anthropic_client)
    malware.set_scanner_override(None)
    storage.set_storage_override(None)
    yield
    providers.set_http_transport(None)
    malware.set_scanner_override(None)
    storage.set_storage_override(None)
    get_settings.cache_clear()


def _forbidden_anthropic_client(*_a: Any) -> Any:
    raise AssertionError("A test tried to create a real Anthropic client. Use the fake_anthropic fixture.")


@pytest.fixture
def settings_env(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Change settings for one test: settings_env(EXTRACTION_PROVIDER="none")."""

    def apply(**values: str) -> None:
        for k, v in values.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()

    return apply


@pytest.fixture
def client() -> Iterator[TestClient]:
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c


# --------------------------------------------------------------------------- fake AI providers


def ai_result(**overrides: Any) -> dict[str, Any]:
    """A well-formed provider response. Pass field=value or field=(value, confidence)."""
    from app.extraction.result import FIELDS

    defaults: dict[str, Any] = {
        "invoice_number": ("INV-1001", 0.97),
        "supplier_name": ("Northwind Supplies Ltd", 0.98),
        "supplier_email": ("billing@northwind.example", 0.95),
        "invoice_date": ("2026-11-02", 0.96),
        "due_date": ("2026-12-02", 0.95),
        "currency": ("GBP", 0.99),
        "subtotal": ("100.00", 0.97),
        "tax_amount": ("20.00", 0.97),
        "total_amount": ("120.00", 0.98),
    }
    defaults.update(overrides)
    fields: dict[str, Any] = {}
    for name in FIELDS:
        v = defaults.get(name, (None, 0.0))
        if not isinstance(v, tuple):
            v = (v, 0.95)
        fields[name] = {"value": v[0], "confidence": v[1]}
    return {
        "fields": fields,
        "line_items": overrides.get("_line_items", []),
        "warnings": overrides.get("_warnings", []),
    }


class _Block:
    def __init__(self, text_value: str) -> None:
        self.type = "text"
        self.text = text_value


class _Message:
    def __init__(self, text_value: str, stop_reason: str = "end_turn") -> None:
        self.content = [_Block(text_value)]
        self.stop_reason = stop_reason


class FakeAnthropic:
    """Scripted stand-in for ``anthropic.Anthropic``. ``script`` items are dicts (returned as JSON text),
    (text, stop_reason) tuples, or exceptions. The last item repeats."""

    def __init__(self) -> None:
        import json

        self._json = json
        self.script: list[Any] = [ai_result()]
        self.calls: list[dict[str, Any]] = []
        self.keys: list[str] = []
        outer = self

        class _Messages:
            def create(self, **kwargs: Any) -> _Message:
                return outer._create(kwargs)

        class _Beta:
            messages = _Messages()

        self.messages = _Messages()
        self.beta = _Beta()

    def set(self, *items: Any) -> None:
        self.script = list(items)

    def factory(self, api_key: str, timeout: float, max_retries: int) -> FakeAnthropic:
        self.keys.append(api_key)
        return self

    def _create(self, kwargs: dict[str, Any]) -> _Message:
        self.calls.append(kwargs)
        item = self.script[min(len(self.calls) - 1, len(self.script) - 1)]
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, tuple):
            return _Message(item[0], item[1])
        if isinstance(item, dict):
            return _Message(self._json.dumps(item))
        return _Message(str(item))


@pytest.fixture
def fake_anthropic(monkeypatch: pytest.MonkeyPatch, settings_env: Callable[..., None]) -> FakeAnthropic:
    from app.extraction import providers

    fake = FakeAnthropic()
    monkeypatch.setattr(providers, "anthropic_client_factory", fake.factory)
    settings_env(ANTHROPIC_API_KEY="test-dummy-anthropic-key", EXTRACTION_PROVIDER="auto")
    return fake


def anthropic_error(kind: str, status: int) -> Exception:
    import anthropic
    import httpx

    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx.Response(status, request=request, json={"error": {"message": "x"}})
    cls = getattr(anthropic, kind)
    return cls(message=f"{kind} test", response=response, body=None)  # type: ignore[no-any-return]


class HttpRecorder:
    """httpx.MockTransport handler for OpenAI/Gemini. ``responses`` items: (status, json) tuples or
    exceptions; the last repeats."""

    def __init__(self) -> None:
        self.responses: list[Any] = []
        self.requests: list[Any] = []

    def __call__(self, request: Any) -> Any:
        import httpx

        self.requests.append(request)
        item = self.responses[min(len(self.requests) - 1, len(self.responses) - 1)]
        if isinstance(item, BaseException):
            raise item
        status, body = item
        return httpx.Response(status, json=body)


@pytest.fixture
def http_ai() -> HttpRecorder:
    import httpx

    from app.extraction import providers

    rec = HttpRecorder()
    providers.set_http_transport(httpx.MockTransport(rec))
    return rec


# --------------------------------------------------------------------------- sample files


def make_pdf(lines: list[str] | None = None, pages: int = 1) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    for p in range(pages):
        y = 800
        for line in lines or ["Sample document"]:
            c.drawString(50, y, line)
            y -= 18
        if p + 1 < pages:
            c.showPage()
    c.save()
    return buf.getvalue()


INVOICE_TEXT = [
    "Northwind Supplies Ltd",
    "billing@northwind.example",
    "INVOICE",
    "Invoice Number: INV-2045",
    "Invoice Date: 2026-11-02",
    "Due Date: 2026-12-02",
    "Subtotal: GBP 250.00",
    "VAT: GBP 50.00",
    "Total Due: GBP 300.00",
]


def make_png(size: tuple[int, int] = (64, 48), fmt: str = "PNG") -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, (200, 220, 240)).save(buf, format=fmt)
    return buf.getvalue()


# --------------------------------------------------------------------------- accounts


class Account:
    def __init__(self, client: TestClient, email: str, token: str, workspace_id: str) -> None:
        self.client = client
        self.email = email
        self.token = token
        self.workspace_id = workspace_id

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def url(self, path: str) -> str:
        return f"/api/workspaces/{self.workspace_id}{path}"

    def get(self, path: str, **kw: Any) -> Any:
        return self.client.get(self.url(path), headers=self.headers, **kw)

    def post(self, path: str, **kw: Any) -> Any:
        return self.client.post(self.url(path), headers=self.headers, **kw)

    def patch(self, path: str, **kw: Any) -> Any:
        return self.client.patch(self.url(path), headers=self.headers, **kw)

    def delete(self, path: str, **kw: Any) -> Any:
        return self.client.request("DELETE", self.url(path), headers=self.headers, **kw)

    # helpers -------------------------------------------------------------
    def create_invoice(self, expect: int = 201, **overrides: Any) -> dict[str, Any]:
        body: dict[str, Any] = {
            "invoice_number": f"INV-{uuid.uuid4().hex[:6].upper()}",
            "supplier_name": "Acme Office Ltd",
            "invoice_date": "2026-10-01",
            "due_date": "2026-10-31",
            "currency": "GBP",
            "subtotal": "100.00",
            "tax_amount": "20.00",
            "total_amount": "120.00",
            **overrides,
        }
        body = {k: v for k, v in body.items() if v is not ...}
        r = self.post("/invoices", json=body)
        assert r.status_code == expect, r.text
        return dict(r.json())

    def invoice(self, invoice_id: str) -> dict[str, Any]:
        r = self.get(f"/invoices/{invoice_id}")
        assert r.status_code == 200, r.text
        return dict(r.json())

    def pay(self, invoice_id: str, amount: str, paid_on: str | None = None, expect: int = 201) -> Any:
        r = self.post(
            f"/invoices/{invoice_id}/payments",
            json={"amount": amount, "paid_on": paid_on or date.today().isoformat()},
        )
        assert r.status_code == expect, r.text
        return r.json()

    def upload(
        self,
        data: bytes,
        filename: str = "invoice.pdf",
        content_type: str = "application/pdf",
        expect: int | None = 201,
        **form: Any,
    ) -> Any:
        r = self.post(
            "/documents",
            files={"file": (filename, data, content_type)},
            data={k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in form.items()},
        )
        if expect is not None:
            assert r.status_code == expect, r.text
        return r


STRONG_PASSWORD = "Correct-Horse-42"


@pytest.fixture
def make_account(client: TestClient) -> Callable[..., Account]:
    def factory(email: str | None = None, password: str = STRONG_PASSWORD, currency: str = "GBP") -> Account:
        email = email or f"user-{uuid.uuid4().hex[:8]}@example.com"
        response = client.post(
            "/api/auth/register",
            json={
                "email": email,
                "password": password,
                "full_name": "Test User",
                "default_currency": currency,
            },
        )
        assert response.status_code == 201, response.text
        token = response.json()["access_token"]
        me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
        return Account(client, email, token, me["workspaces"][0]["id"])

    return factory


@pytest.fixture
def account(make_account: Callable[..., Account]) -> Account:
    return make_account()


def add_member(owner: Account, member: Account, role: str) -> str:
    response = owner.client.post(
        f"/api/workspaces/{owner.workspace_id}/members",
        headers=owner.headers,
        json={"email": member.email, "role": role},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def as_member(owner: Account, member: Account) -> Account:
    """The member acting inside the owner's workspace."""
    return Account(member.client, member.email, member.token, owner.workspace_id)


def run_extraction() -> int:
    from app.extraction.pipeline import run_pending

    return run_pending()
