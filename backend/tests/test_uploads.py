"""Upload security: type checks, active PDF content, image bombs, malware scanning, private downloads."""

from __future__ import annotations

import io
from collections.abc import Callable

import pytest

from app.services.file_validation import UploadRejected, safe_filename, validate_upload
from tests.conftest import Account, make_pdf, make_png

JS_PDF = (
    b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R/OpenAction 3 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[4 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</S/JavaScript/JS(app.alert(1))>>endobj\n"
    b"4 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>endobj\n"
    b"trailer<</Root 1 0 R>>\n%%EOF"
)


def test_valid_pdf_png_jpg_upload_and_private_download(account: Account) -> None:
    pdf = make_pdf(["hello"])
    r = account.upload(pdf, filename="March invoice.pdf", extract=False).json()
    assert r["document"]["content_type"] == "application/pdf"
    assert r["document"]["page_count"] == 1
    assert r["invoice_id"]
    draft = account.invoice(r["invoice_id"])
    assert draft["review_status"] == "needs_review"
    assert draft["source"] == "upload"
    doc_id = r["document"]["id"]

    dl = account.get(f"/documents/{doc_id}/download")
    assert dl.status_code == 200
    assert dl.content == pdf  # original preserved byte-for-byte
    assert dl.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in dl.headers["content-security-policy"]
    assert dl.headers["content-disposition"].startswith("attachment;")
    assert "no-store" in dl.headers["cache-control"]
    inline = account.get(f"/documents/{doc_id}/download", params={"disposition": "inline"})
    assert inline.headers["content-disposition"].startswith("inline;")
    # no token -> no file
    assert account.client.get(account.url(f"/documents/{doc_id}/download")).status_code == 401

    png = account.upload(make_png(), filename="scan.png", content_type="image/png", extract=False).json()
    assert png["document"]["content_type"] == "image/png"
    jpg = account.upload(
        make_png(fmt="JPEG"), filename="photo.JPG", content_type="image/jpeg", extract=False
    ).json()
    assert jpg["document"]["content_type"] == "image/jpeg"


def test_upload_to_existing_invoice(account: Account) -> None:
    inv = account.create_invoice()
    r = account.upload(make_pdf(), invoice_id=inv["id"]).json()
    assert r["invoice_id"] == inv["id"]
    assert r["extraction"]["status"] == "not_requested"  # confirmed invoices are never overwritten
    assert len(account.invoice(inv["id"])["documents"]) == 1


@pytest.mark.parametrize(
    ("filename", "content_type", "data", "message"),
    [
        ("invoice.exe", "application/octet-stream", b"MZ\x90\x00", "Only PDF, PNG and JPG"),
        ("invoice.html", "text/html", b"<html><script>alert(1)</script>", "Only PDF, PNG and JPG"),
        ("invoice.svg", "image/svg+xml", b"<svg onload=alert(1)>", "Only PDF, PNG and JPG"),
        ("invoice.pdf", "application/pdf", b"MZ\x90\x00 not a pdf", "not a valid PDF"),
        ("invoice.pdf", "application/pdf", b"", "empty"),
        ("invoice.png", "image/png", make_pdf(), "do not match"),
        ("invoice.pdf", "image/png", make_pdf(), "reported by your browser"),
        ("invoice.pdf", "application/pdf", JS_PDF, "active content"),
        (
            "invoice.pdf",
            "application/pdf",
            JS_PDF.replace(b"/JavaScript", b"/J#61vaScript").replace(b"/JS", b"/J#53"),
            "active content",
        ),
        ("invoice.pdf", "application/pdf", b"%PDF-1.4\n garbage", "could not be read"),
        ("invoice.png", "image/png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 40, "could not be read"),
        ("invoice.png", "image/png", make_png((8, 8)), "too small"),
    ],
)
def test_rejected_uploads(
    account: Account, filename: str, content_type: str, data: bytes, message: str
) -> None:
    r = account.upload(data, filename=filename, content_type=content_type, expect=422)
    assert message.lower() in r.json()["detail"].lower()
    assert account.get("/documents").json()["total"] == 0
    assert account.get("/invoices").json()["total"] == 0  # nothing half-created


def test_encrypted_pdf_rejected() -> None:
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf())))
    writer.encrypt("secret")
    buf = io.BytesIO()
    writer.write(buf)
    with pytest.raises(UploadRejected, match="Password-protected"):
        validate_upload("x.pdf", "application/pdf", buf.getvalue())


def test_pdf_page_and_size_limits(settings_env: Callable[..., None], account: Account) -> None:
    settings_env(MAX_PDF_PAGES="2")
    with pytest.raises(UploadRejected, match="pages"):
        validate_upload("x.pdf", "application/pdf", make_pdf(pages=3))
    settings_env(MAX_UPLOAD_MB="1")
    big = make_pdf() + b"%" + b"0" * (1024 * 1024 + 10)
    r = account.upload(big, expect=None)
    assert r.status_code in (413, 422)


def test_image_pixel_bomb_rejected(settings_env: Callable[..., None]) -> None:
    settings_env(MAX_IMAGE_PIXELS="10000")
    with pytest.raises(UploadRejected, match="too many pixels"):
        validate_upload("big.png", "image/png", make_png((200, 200)))


def test_malware_scanner_blocks_and_fails_closed(account: Account) -> None:
    from app.services import malware

    malware.set_scanner_override(lambda _d: "infected:Eicar-Test-Signature")
    r = account.upload(make_pdf(), expect=422)
    assert "malware" in r.json()["detail"]

    def down(_d: bytes) -> str:
        raise OSError("clamd down")

    malware.set_scanner_override(down)
    r = account.upload(make_pdf(), expect=422)
    assert "unavailable" in r.json()["detail"]

    malware.set_scanner_override(lambda _d: "clean")
    r = account.upload(make_pdf(), extract=False).json()
    assert r["document"]["scan_status"] == "clean"


def test_safe_filename_strips_paths_and_controls() -> None:
    assert safe_filename("../../etc/passwd.pdf", ".pdf") == "passwd.pdf"
    assert "\\" not in safe_filename("C:\\Windows\\evil.pdf", ".pdf")
    assert "\n" not in safe_filename("a\nb.pdf", ".pdf")
    assert safe_filename("", ".pdf").endswith(".pdf")


def test_upload_without_content_length_is_refused(account: Account) -> None:
    def body():  # type: ignore[no-untyped-def]
        yield b"--x\r\n"

    r = account.client.post(
        account.url("/documents"),
        headers={**account.headers, "content-type": "multipart/form-data; boundary=x"},
        content=body(),
    )
    assert r.status_code == 411


def test_local_storage_backend_round_trip(tmp_path: object, account: Account) -> None:
    from app.services.storage import LocalStorage, StorageError, set_storage_override

    storage = LocalStorage(str(tmp_path))
    set_storage_override(storage)
    pdf = make_pdf(["local"])
    doc = account.upload(pdf, extract=False).json()["document"]
    assert account.get(f"/documents/{doc['id']}/download").content == pdf
    with pytest.raises(StorageError):
        storage._path("../outside.bin")
    assert account.delete(f"/documents/{doc['id']}").status_code == 204
