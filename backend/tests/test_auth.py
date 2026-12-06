"""Authentication: registration, login, refresh rotation, CSRF guard, logout and account deletion."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from tests.conftest import STRONG_PASSWORD, Account

CSRF = {"X-IP-Client": "web"}


def test_register_creates_workspace_with_currency_and_categories(client: TestClient) -> None:
    r = client.post(
        "/api/auth/register",
        json={"email": "Owner@Example.com", "password": STRONG_PASSWORD, "default_currency": "eur"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["user"]["email"] == "owner@example.com"
    assert "ip_refresh" in r.cookies
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    me = client.get("/api/auth/me", headers=headers).json()
    ws = me["workspaces"][0]
    assert ws["role"] == "owner"
    assert ws["default_currency"] == "EUR"
    cats = client.get(f"/api/workspaces/{ws['id']}/categories", headers=headers).json()
    assert len(cats) >= 5


def test_register_rejects_weak_password_duplicate_email_and_bad_currency(client: TestClient) -> None:
    assert (
        client.post("/api/auth/register", json={"email": "a@example.com", "password": "short"}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/register", json={"email": "a@example.com", "password": "alllowercaseletters"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/register",
            json={"email": "a@example.com", "password": STRONG_PASSWORD, "default_currency": "XXX"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/register", json={"email": "a@example.com", "password": STRONG_PASSWORD}
        ).status_code
        == 201
    )
    dup = client.post("/api/auth/register", json={"email": "A@example.com", "password": STRONG_PASSWORD})
    assert dup.status_code == 409


def test_login_wrong_password_is_generic(client: TestClient, account: Account) -> None:
    bad = client.post("/api/auth/login", json={"email": account.email, "password": "Wrong-Password-1"})
    unknown = client.post(
        "/api/auth/login", json={"email": "nobody@example.com", "password": "Wrong-Password-1"}
    )
    assert bad.status_code == unknown.status_code == 401
    assert bad.json()["detail"] == unknown.json()["detail"]
    ok = client.post("/api/auth/login", json={"email": account.email.upper(), "password": STRONG_PASSWORD})
    assert ok.status_code == 200


def test_login_is_rate_limited(client: TestClient, account: Account) -> None:
    codes = [
        client.post(
            "/api/auth/login", json={"email": account.email, "password": "Wrong-Password-1"}
        ).status_code
        for _ in range(10)
    ]
    assert 429 in codes


def test_protected_routes_need_a_valid_token(client: TestClient, account: Account) -> None:
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-token"}).status_code == 401
    assert client.get(f"/api/workspaces/{account.workspace_id}/invoices").status_code == 401


def test_refresh_requires_csrf_header_and_rotates(client: TestClient, account: Account) -> None:
    client.post("/api/auth/login", json={"email": account.email, "password": STRONG_PASSWORD})
    old_cookie = client.cookies.get("ip_refresh")
    assert client.post("/api/auth/refresh").status_code == 403  # no CSRF header
    r = client.post("/api/auth/refresh", headers=CSRF)
    assert r.status_code == 200, r.text
    new_cookie = client.cookies.get("ip_refresh")
    assert new_cookie and new_cookie != old_cookie

    # Re-using the rotated token revokes the whole family (theft detection).
    client.cookies.clear()
    client.cookies.set("ip_refresh", old_cookie or "")
    assert client.post("/api/auth/refresh", headers=CSRF).status_code == 401
    client.cookies.clear()
    client.cookies.set("ip_refresh", new_cookie)
    assert client.post("/api/auth/refresh", headers=CSRF).status_code == 401


def test_logout_revokes_refresh_and_logout_all_revokes_access_tokens(
    client: TestClient, account: Account
) -> None:
    client.post("/api/auth/login", json={"email": account.email, "password": STRONG_PASSWORD})
    assert client.post("/api/auth/logout", headers=CSRF).status_code == 204
    assert client.post("/api/auth/refresh", headers=CSRF).status_code == 401

    assert client.post("/api/auth/logout-all", headers=account.headers).status_code == 204
    assert client.get("/api/auth/me", headers=account.headers).status_code == 401


def test_change_password(client: TestClient, account: Account) -> None:
    r = client.post(
        "/api/auth/change-password",
        headers=account.headers,
        json={"current_password": "Wrong-Password-1", "new_password": "Another-Strong-77"},
    )
    assert r.status_code in (400, 401, 403)
    r = client.post(
        "/api/auth/change-password",
        headers=account.headers,
        json={"current_password": STRONG_PASSWORD, "new_password": "Another-Strong-77"},
    )
    assert r.status_code == 200, r.text
    ok = client.post("/api/auth/login", json={"email": account.email, "password": "Another-Strong-77"})
    assert ok.status_code == 200


def test_password_reset_request_does_not_leak_accounts(client: TestClient, account: Account) -> None:
    a = client.post("/api/auth/password-reset/request", json={"email": account.email})
    b = client.post("/api/auth/password-reset/request", json={"email": "missing@example.com"})
    assert a.status_code == b.status_code == 202
    assert a.json() == b.json()


def test_delete_account_removes_owned_workspace(
    client: TestClient, make_account: Callable[..., Account]
) -> None:
    owner = make_account()
    owner.create_invoice()
    other = make_account()
    r = client.request("DELETE", "/api/auth/me", headers=owner.headers, json={"password": STRONG_PASSWORD})
    assert r.status_code == 204, r.text
    assert (
        client.post("/api/auth/login", json={"email": owner.email, "password": STRONG_PASSWORD}).status_code
        == 401
    )
    # other accounts are untouched
    assert other.get("/invoices").status_code == 200
