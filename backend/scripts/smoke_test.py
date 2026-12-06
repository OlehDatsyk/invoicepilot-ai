"""End-to-end smoke test against a running deployment, using synthetic data only.

    python scripts/smoke_test.py https://your-app.onrender.com

It registers a throwaway account and checks: readiness, security headers, the SPA, auth and refresh
rotation, a synthetic PDF upload (private download, no public URL), extraction with the FREE local PDF
reader (never a paid AI call: if the server has an AI key configured the upload is sent with
extract=false), manual invoice entry, review/confirm with warnings, partial payments, analytics,
CSV/PDF exports, cross-workspace isolation and unauthenticated access. It then deletes the workspace
and the account it created. Requires the backend's dependencies (httpx, reportlab).
"""

from __future__ import annotations

import io
import secrets
import sys
import time
from datetime import date, timedelta
from typing import Any

import httpx
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

CLIENT = {"X-IP-Client": "web"}


class Check:
    def __init__(self) -> None:
        self.failures: list[str] = []

    def __call__(self, name: str, ok: bool, detail: str = "") -> bool:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}{f' - {detail}' if detail and not ok else ''}")
        if not ok:
            self.failures.append(name)
        return ok


def synthetic_pdf() -> bytes:
    """A made-up invoice for a fictional supplier (no real customer data)."""
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4)
    lines = [
        "Smoke Test Supplies Ltd",
        "INVOICE",
        "Invoice Number: SMOKE-001",
        f"Invoice Date: {date.today().isoformat()}",
        f"Due Date: {(date.today() + timedelta(days=30)).isoformat()}",
        "Subtotal: GBP 100.00",
        "VAT: GBP 20.00",
        "Total Due: GBP 120.00",
    ]
    for i, line in enumerate(lines):
        pdf.drawString(72, 770 - i * 18, line)
    pdf.save()
    return buf.getvalue()


def register(c: httpx.Client, email: str, password: str, workspace: str) -> str:
    r = c.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": password,
            "full_name": "Smoke Test",
            "workspace_name": workspace,
            "default_currency": "GBP",
        },
    )
    r.raise_for_status()
    return str(r.json()["access_token"])


def wait_extraction(c: httpx.Client, url: str, auth: dict[str, str], timeout: float = 120) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    data: dict[str, Any] = {}
    while time.monotonic() < deadline:
        data = c.get(url, headers=auth).json()
        if data.get("extraction_status") not in ("queued", "processing"):
            return data
        time.sleep(2)
    return data


def main(base: str) -> int:
    check = Check()
    password = "Sm0ke-" + secrets.token_urlsafe(12)
    email = f"smoke-{secrets.token_hex(4)}@example.com"
    other_email = f"smoke-{secrets.token_hex(4)}@example.com"
    ws_name = f"Smoke {secrets.token_hex(2)}"
    with httpx.Client(base_url=base, headers=CLIENT, timeout=90, follow_redirects=False) as c:
        print(f"Smoke test against {base}")
        r = c.get("/api/health/ready")
        ready = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        checks = ready.get("checks", {})
        check("readiness", r.status_code == 200 and ready.get("status") == "ok", r.text[:300])
        check("database migrated", checks.get("migration") not in (None, "missing"))
        check("storage is private (not local disk)", checks.get("storage") in ("database", "s3"))
        print(f"  [INFO] extraction: {checks.get('extraction')}  worker: {checks.get('embedded_worker')}")

        r = c.get("/")
        check("SPA served", r.status_code == 200 and '<div id="root">' in r.text)
        check("CSP header", "default-src 'self'" in r.headers.get("content-security-policy", ""))
        check("nosniff header", r.headers.get("x-content-type-options") == "nosniff")
        check("frame protection", r.headers.get("x-frame-options") == "DENY")
        check("SPA deep link", '<div id="root">' in c.get("/app/invoices").text)
        check("API docs hidden in production", c.get("/api/docs").status_code == 404)
        check("unauthenticated API refused", c.get("/api/auth/me").status_code == 401)

        token = register(c, email, password, ws_name)
        auth = {"Authorization": f"Bearer {token}"}
        me = c.get("/api/auth/me", headers=auth).json()
        ws = me["workspaces"][0]["id"]
        api = f"/api/workspaces/{ws}"
        check("register + me", me["user"]["email"] == email)
        r = c.post("/api/auth/refresh")
        check("refresh cookie rotation", r.status_code == 200, r.text[:200])
        if base.startswith("https://"):
            refresh = [ck for ck in c.cookies.jar if ck.name == "ip_refresh"]
            check("refresh cookie is Secure", bool(refresh) and all(ck.secure for ck in refresh))

        status = c.get(f"{api}/extraction/status", headers=auth).json()
        ai_mode = status.get("mode") == "ai"
        print(f"  [INFO] extraction provider: {status.get('provider')} ({status.get('mode')})")

        # 1. Upload a synthetic PDF. Never trigger a paid AI call from the smoke test.
        pdf = synthetic_pdf()
        r = c.post(
            f"{api}/documents",
            headers=auth,
            files={"file": ("smoke-invoice.pdf", pdf, "application/pdf")},
            data={"extract": "false" if ai_mode else "true"},
        )
        check("upload PDF", r.status_code == 201, r.text[:300])
        up = r.json()
        doc_id, draft_id = up["document"]["id"], up["invoice_id"]
        r = c.get(f"{api}/documents/{doc_id}/download", headers=auth)
        check("private download returns the original bytes", r.status_code == 200 and r.content == pdf)
        check("download is sandboxed", "sandbox" in r.headers.get("content-security-policy", ""))
        check("download needs auth", c.get(f"{api}/documents/{doc_id}/download").status_code == 401)
        check("no public URL in API", "url" not in {k.lower() for k in up["document"]})
        r = c.post(
            f"{api}/documents",
            headers=auth,
            files={"file": ("evil.pdf", b"MZ\x90\x00not a pdf", "application/pdf")},
        )
        check("fake PDF rejected", r.status_code == 422, r.text[:200])

        if not ai_mode and status.get("mode") == "local_text":
            doc = wait_extraction(c, f"{api}/documents/{doc_id}", auth)
            check("local extraction completed", doc.get("extraction_status") == "completed", str(doc)[:300])
            inv = c.get(f"{api}/invoices/{draft_id}", headers=auth).json()
            check("extracted total", inv.get("total_amount") == "120.00", str(inv.get("total_amount")))
            r = c.post(f"{api}/invoices/{draft_id}/confirm", headers=auth, json={})
            check("low-confidence confirm needs acknowledgement", r.status_code == 409, r.text[:200])
            r = c.post(
                f"{api}/invoices/{draft_id}/confirm", headers=auth, json={"acknowledge_warnings": True}
            )
            check("confirm with acknowledgement", r.status_code == 200, r.text[:200])
        else:
            print(
                "  [INFO] skipped extraction checks (AI provider configured; no paid calls from smoke tests)"
            )

        # 2. Manual entry, partial payment, duplicates.
        manual = {
            "supplier_name": "Smoke Manual Ltd",
            "invoice_number": "SM-42",
            "invoice_date": date.today().isoformat(),
            "due_date": (date.today() + timedelta(days=14)).isoformat(),
            "currency": "GBP",
            "subtotal": "50.00",
            "tax_amount": "10.00",
            "total_amount": "60.00",
        }
        r = c.post(f"{api}/invoices", headers=auth, json=manual)
        check("manual invoice created", r.status_code == 201, r.text[:300])
        inv_id = r.json()["id"]
        r = c.post(
            f"{api}/invoices/{inv_id}/payments",
            headers=auth,
            json={"amount": "25.00", "paid_on": date.today().isoformat()},
        )
        body = r.json()
        check("partial payment", r.status_code == 201 and body.get("outstanding") == "35.00", r.text[:200])
        r = c.post(
            f"{api}/invoices/{inv_id}/payments",
            headers=auth,
            json={"amount": "35.01", "paid_on": date.today().isoformat()},
        )
        check("overpayment rejected", r.status_code == 422)
        r = c.post(f"{api}/invoices", headers=auth, json={**manual, "save_as_draft": True})
        dup = r.json()
        check("duplicate warning", bool(dup.get("possible_duplicates")), str(dup.get("possible_duplicates")))

        # 3. Analytics and exports.
        dash = c.get(f"{api}/dashboard", headers=auth)
        check("dashboard", dash.status_code == 200)
        check(
            "analytics",
            c.get(f"{api}/analytics", params={"currency": "GBP"}, headers=auth).status_code == 200,
        )
        r = c.get(f"{api}/exports/invoices.csv", headers=auth)
        check("CSV export", r.status_code == 200 and "SM-42" in r.text)
        r = c.get(f"{api}/exports/report.pdf", params={"currency": "GBP"}, headers=auth)
        check("PDF report", r.status_code == 200 and r.content.startswith(b"%PDF"))

        # 4. Isolation: a second account cannot see the first workspace.
        other = register(c, other_email, password, "Smoke other")
        o_auth = {"Authorization": f"Bearer {other}"}
        check(
            "cross-workspace invoice hidden",
            c.get(f"{api}/invoices/{inv_id}", headers=o_auth).status_code in (403, 404),
        )
        check(
            "cross-workspace document hidden",
            c.get(f"{api}/documents/{doc_id}/download", headers=o_auth).status_code in (403, 404),
        )

        # 5. Clean up everything this script created.
        r = c.request("DELETE", api, headers=auth, json={"confirm_name": ws_name, "password": password})
        check("workspace deleted", r.status_code == 204, r.text[:200])
        for tok in (token, other):
            r = c.request(
                "DELETE",
                "/api/auth/me",
                headers={"Authorization": f"Bearer {tok}"},
                json={"password": password},
            )
            check("account deleted", r.status_code == 204, r.text[:200])

    if check.failures:
        print(f"\n{len(check.failures)} check(s) FAILED: {', '.join(check.failures)}")
        return 1
    print("\nAll smoke checks passed.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1].rstrip("/")))
