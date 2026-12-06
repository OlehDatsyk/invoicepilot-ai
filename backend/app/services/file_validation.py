"""Upload validation: extension allow-list, size limits, magic-byte sniffing, structural parsing and
active-content checks. Anything that fails is rejected before it is stored.

Supported types: PDF, PNG and JPEG. The browser's claimed Content-Type is never trusted on its own; the
detected type must agree with the file extension.
"""

from __future__ import annotations

import io
import re
import unicodedata
import warnings
from dataclasses import dataclass

from app.config import get_settings

ALLOWED = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
CLAIMED_OK = {
    "application/pdf": {"application/pdf", "application/x-pdf", "application/octet-stream", ""},
    "image/png": {"image/png", "application/octet-stream", ""},
    "image/jpeg": {"image/jpeg", "image/jpg", "image/pjpeg", "application/octet-stream", ""},
}

# PDF names that can run code, launch programs or carry hidden payloads.
_ACTIVE_PDF_NAMES = (
    b"/JavaScript",
    b"/JS",
    b"/Launch",
    b"/EmbeddedFile",
    b"/RichMedia",
    b"/XFA",
    b"/SubmitForm",
    b"/ImportData",
)
_HEX_NAME = re.compile(rb"#([0-9A-Fa-f]{2})")


class UploadRejected(ValueError):
    """The file is not acceptable. ``str(exc)`` is safe to show to the user."""


@dataclass
class ValidatedFile:
    content_type: str
    extension: str
    safe_filename: str
    page_count: int | None


def safe_filename(name: str | None, default_ext: str = "") -> str:
    """Display-only filename: no paths, control characters or shell/HTML specials; max 120 chars."""
    name = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = unicodedata.normalize("NFKC", name)
    name = "".join(c for c in name if c.isprintable() and c not in "<>:\"/\\|?*;`$&'")
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        name = "document" + default_ext
    if len(name) > 120:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:110] + dot + ext[:8]) if dot else name[:120]
    return name


def sniff(data: bytes) -> str | None:
    if data.startswith(b"%PDF-") or (b"%PDF-" in data[:1024]):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return None


def _normalise_pdf_names(data: bytes) -> bytes:
    # "/J#61vaScript" is the same name as "/JavaScript"; decode #xx escapes before scanning.
    return _HEX_NAME.sub(lambda m: bytes([int(m.group(1), 16)]), data)


def _active_content_in_bytes(data: bytes) -> list[str]:
    normalised = _normalise_pdf_names(data)
    found = []
    for name in _ACTIVE_PDF_NAMES:
        # Match the name followed by a delimiter so /JSON or /JSFoo do not count as /JS.
        if re.search(re.escape(name) + rb"(?=[\s/<>\[\]()%]|$)", normalised):
            found.append(name.decode())
    return found


def _active_content_in_objects(reader: object) -> list[str]:
    """Walk the parsed object graph too: names inside compressed object streams are invisible to a raw
    byte scan."""
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject

    found: set[str] = set()
    seen: set[int] = set()
    targets = {n.decode() for n in _ACTIVE_PDF_NAMES}
    budget = [20000]

    def visit(obj: object, depth: int) -> None:
        if depth > 40 or budget[0] <= 0:
            return
        budget[0] -= 1
        if isinstance(obj, IndirectObject):
            key = obj.idnum * 100000 + obj.generation
            if key in seen:
                return
            seen.add(key)
            try:
                obj = obj.get_object()
            except Exception:
                return
        if isinstance(obj, DictionaryObject):
            for k, v in obj.items():
                if k in targets:
                    found.add(k)
                if k == "/S" and str(v) in targets:
                    found.add(str(v))
                visit(v, depth + 1)
        elif isinstance(obj, ArrayObject):
            for v in obj:
                visit(v, depth + 1)

    trailer = getattr(reader, "trailer", None)
    if trailer is not None:
        visit(trailer.get("/Root"), 0)
    return sorted(found)


def _validate_pdf(data: bytes) -> int:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    s = get_settings()
    if s.reject_active_pdf_content:
        active = _active_content_in_bytes(data)
        if active:
            raise UploadRejected(
                "This PDF contains active content (" + ", ".join(active) + ") such as scripts, embedded "
                "files or forms that submit data, and was rejected for safety. Print it to a new PDF and try again."
            )
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            reader = PdfReader(io.BytesIO(data), strict=False)
            if reader.is_encrypted:
                raise UploadRejected(
                    "Password-protected PDFs are not supported. Remove the password and try again."
                )
            pages = len(reader.pages)
            if s.reject_active_pdf_content:
                active = _active_content_in_objects(reader)
                if active:
                    raise UploadRejected(
                        "This PDF contains active content ("
                        + ", ".join(active)
                        + ") and was rejected for safety."
                    )
    except UploadRejected:
        raise
    except (
        PdfReadError,
        ValueError,
        KeyError,
        TypeError,
        OSError,
        RecursionError,
        IndexError,
        AttributeError,
    ) as exc:
        raise UploadRejected("The PDF could not be read. It may be corrupted or incomplete.") from exc
    if pages == 0:
        raise UploadRejected("The PDF has no pages.")
    if pages > s.max_pdf_pages:
        raise UploadRejected(f"The PDF has {pages} pages; the limit is {s.max_pdf_pages}.")
    return pages


def _validate_image(data: bytes, expected: str) -> None:
    from PIL import Image, UnidentifiedImageError

    s = get_settings()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as img:
                fmt = (img.format or "").upper()
                width, height = img.size
                if width * height > s.max_image_pixels:
                    raise UploadRejected("The image is too large (too many pixels).")
                if width < 16 or height < 16:
                    raise UploadRejected("The image is too small to be an invoice.")
                img.verify()
            # verify() leaves the image unusable; reopen and decode fully to catch truncated data.
            with Image.open(io.BytesIO(data)) as img:
                img.load()
    except UploadRejected:
        raise
    except (
        UnidentifiedImageError,
        OSError,
        SyntaxError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise UploadRejected("The image could not be read. It may be corrupted or not a real image.") from exc
    if {"PNG": "image/png", "JPEG": "image/jpeg", "MPO": "image/jpeg"}.get(fmt) != expected:
        raise UploadRejected("The file contents do not match its extension.")


def validate_upload(filename: str | None, claimed_type: str | None, data: bytes) -> ValidatedFile:
    s = get_settings()
    name = (filename or "").strip()
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if ext not in ALLOWED:
        raise UploadRejected("Only PDF, PNG and JPG files are accepted.")
    if not data:
        raise UploadRejected("The file is empty.")
    if len(data) > s.max_upload_bytes:
        raise UploadRejected(f"The file is larger than {s.max_upload_mb} MB.")
    expected = ALLOWED[ext]
    detected = sniff(data)
    if detected is None:
        raise UploadRejected("The file is not a valid PDF, PNG or JPG.")
    if detected != expected:
        raise UploadRejected("The file contents do not match its extension.")
    claimed = (claimed_type or "").split(";")[0].strip().lower()
    if claimed not in CLAIMED_OK[expected]:
        raise UploadRejected("The file type reported by your browser does not match the file contents.")
    pages = _validate_pdf(data) if expected == "application/pdf" else None
    if expected != "application/pdf":
        _validate_image(data, expected)
    return ValidatedFile(
        content_type=expected, extension=ext, safe_filename=safe_filename(name, ext), page_count=pages
    )
