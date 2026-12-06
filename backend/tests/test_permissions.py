"""Workspace isolation (no cross-tenant access, including IDOR) and role permissions."""

from __future__ import annotations

from collections.abc import Callable

from tests.conftest import Account, add_member, as_member, make_pdf


def test_other_workspace_data_is_invisible(make_account: Callable[..., Account]) -> None:
    alice, mallory = make_account(), make_account()
    inv = alice.create_invoice()
    up = alice.upload(make_pdf(), extract=False).json()
    doc_id, draft_id = up["document"]["id"], up["invoice_id"]
    pay = alice.pay(inv["id"], "10.00")["payments"][0]["id"]

    # Mallory uses Alice's IDs inside her own workspace -> 404, never data.
    for path in (
        f"/invoices/{inv['id']}",
        f"/invoices/{draft_id}",
        f"/documents/{doc_id}",
        f"/documents/{doc_id}/download",
        f"/invoices/{inv['id']}/duplicates",
    ):
        assert mallory.get(path).status_code == 404, path
    assert mallory.patch(f"/invoices/{inv['id']}", json={"notes": "x"}).status_code == 404
    assert mallory.delete(f"/invoices/{inv['id']}").status_code == 404
    assert mallory.delete(f"/invoices/{inv['id']}/payments/{pay}").status_code == 404
    assert (
        mallory.post(
            f"/invoices/{inv['id']}/payments", json={"amount": "1", "paid_on": "2026-01-01"}
        ).status_code
        == 404
    )
    assert mallory.post(f"/documents/{doc_id}/attach", json={"invoice_id": None}).status_code == 404
    # attaching her document to Alice's invoice fails too
    own = mallory.upload(make_pdf(["other"]), extract=False).json()["document"]["id"]
    assert mallory.post(f"/documents/{own}/attach", json={"invoice_id": inv["id"]}).status_code == 404
    assert mallory.upload(make_pdf(), invoice_id=inv["id"], expect=404)
    other_mine = mallory.create_invoice()
    assert mallory.post(f"/invoices/{other_mine['id']}/duplicates/{inv['id']}/dismiss").status_code == 404

    # Mallory cannot use Alice's workspace at all.
    as_mallory = as_member(alice, mallory)
    for path in (
        "/invoices",
        "/documents",
        "/payments",
        "/dashboard",
        "/analytics",
        "/exports/invoices.csv",
        "/activity",
    ):
        assert as_mallory.get(path).status_code in (403, 404), path

    # Lists and aggregates only contain her own rows.
    assert mallory.get("/invoices").json()["total"] == 2  # her invoice + the draft from her upload
    assert mallory.get("/documents").json()["total"] == 1
    assert mallory.get("/payments").json()["total"] == 0
    csv_text = mallory.get("/exports/invoices.csv").text
    assert inv["invoice_number"] not in csv_text


def test_viewer_is_read_only(make_account: Callable[..., Account]) -> None:
    owner, viewer_acc = make_account(), make_account()
    add_member(owner, viewer_acc, "viewer")
    viewer = as_member(owner, viewer_acc)
    inv = owner.create_invoice()
    assert viewer.get(f"/invoices/{inv['id']}").status_code == 200
    assert viewer.get("/exports/invoices.csv").status_code == 200
    assert viewer.post("/invoices", json={"supplier_name": "X", "save_as_draft": True}).status_code == 403
    assert viewer.patch(f"/invoices/{inv['id']}", json={"notes": "x"}).status_code == 403
    assert (
        viewer.post(
            f"/invoices/{inv['id']}/payments", json={"amount": "1", "paid_on": "2026-01-01"}
        ).status_code
        == 403
    )
    assert viewer.upload(make_pdf(), expect=403)
    assert viewer.post("/categories", json={"name": "Hack"}).status_code == 403


def test_editor_can_work_but_not_delete_or_manage(make_account: Callable[..., Account]) -> None:
    owner, editor_acc, someone = make_account(), make_account(), make_account()
    add_member(owner, editor_acc, "editor")
    editor = as_member(owner, editor_acc)
    inv = editor.create_invoice()
    body = editor.pay(inv["id"], "10.00")
    assert editor.delete(f"/invoices/{inv['id']}/payments/{body['payments'][0]['id']}").status_code == 403
    assert editor.delete(f"/invoices/{inv['id']}").status_code == 403
    assert editor.post("/members", json={"email": someone.email, "role": "viewer"}).status_code == 403
    assert (
        editor.client.patch(
            f"/api/workspaces/{owner.workspace_id}", headers=editor.headers, json={"name": "Mine"}
        ).status_code
        == 403
    )


def test_admin_cannot_create_admins_or_touch_owner(make_account: Callable[..., Account]) -> None:
    owner, admin_acc, other = make_account(), make_account(), make_account()
    add_member(owner, admin_acc, "admin")
    admin = as_member(owner, admin_acc)
    assert admin.post("/members", json={"email": other.email, "role": "admin"}).status_code == 403
    assert admin.post("/members", json={"email": other.email, "role": "owner"}).status_code == 403
    assert admin.post("/members", json={"email": other.email, "role": "editor"}).status_code == 201
    members = admin.get("/members").json()
    owner_row = next(
        m for m in (members["items"] if isinstance(members, dict) else members) if m["role"] == "owner"
    )
    assert admin.patch(f"/members/{owner_row['id']}", json={"role": "viewer"}).status_code == 403
    assert admin.delete(f"/members/{owner_row['id']}").status_code in (400, 403)
    inv = admin.create_invoice()
    assert admin.delete(f"/invoices/{inv['id']}").status_code == 204


def test_removed_member_loses_access(make_account: Callable[..., Account]) -> None:
    owner, member_acc = make_account(), make_account()
    mid = add_member(owner, member_acc, "editor")
    member = as_member(owner, member_acc)
    assert member.get("/invoices").status_code == 200
    assert owner.delete(f"/members/{mid}").status_code == 204
    assert member.get("/invoices").status_code in (403, 404)


def test_activity_log_hides_ip_from_non_admins(make_account: Callable[..., Account]) -> None:
    owner, viewer_acc = make_account(), make_account()
    add_member(owner, viewer_acc, "viewer")
    owner.create_invoice()
    owner_items = owner.get("/activity").json()["items"]
    viewer_items = as_member(owner, viewer_acc).get("/activity").json()["items"]
    assert owner_items and viewer_items
    assert all(i.get("ip_address") in (None, "") for i in viewer_items)
