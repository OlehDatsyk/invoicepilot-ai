"""Document upload, listing, private download, re-extraction, attaching and deletion."""

from __future__ import annotations

import contextlib
import hashlib
import logging
import uuid
from typing import Any, Literal
from urllib.parse import quote

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import WorkspaceContext, get_scoped, require_role, workspace_context
from app.extraction.pipeline import provider_status, queue_extraction
from app.models import Document, ExtractionStatus, Invoice, ReviewStatus, Role
from app.ratelimit import enforce
from app.routers.invoices import _document_out
from app.services import audit, duplicates, malware
from app.services.file_validation import UploadRejected, validate_upload
from app.services.storage import StorageError, get_storage

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["documents"])
log = logging.getLogger(__name__)


class AttachIn(BaseModel):
    invoice_id: uuid.UUID | None


async def _read_limited(file: UploadFile, limit: int) -> bytes:
    chunks: list[bytes] = []
    size = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        size += len(chunk)
        if size > limit:
            raise UploadRejected(f"The file is larger than {limit // (1024 * 1024)} MB.")
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/documents", status_code=status.HTTP_201_CREATED)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    invoice_id: uuid.UUID | None = Form(None),
    extract: bool = Form(True),
    ctx: WorkspaceContext = Depends(require_role(Role.EDITOR)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Upload a PDF/PNG/JPG invoice. Without ``invoice_id`` a draft invoice is created for review and,
    when a provider is configured, extraction is queued. The original file is preserved unchanged."""
    s = get_settings()
    enforce(request, "upload", limit=40, window_seconds=600, subject=str(ctx.user.id))
    try:
        data = await _read_limited(file, s.max_upload_bytes)
        checked = validate_upload(file.filename, file.content_type, data)
        scan_status = malware.scan(data)
    except UploadRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    finally:
        await file.close()

    target: Invoice | None = None
    if invoice_id is not None:
        target = get_scoped(db, Invoice, invoice_id, ctx, "Invoice")

    sha = hashlib.sha256(data).hexdigest()
    same_file = duplicates.file_already_uploaded(db, ctx.workspace_id, sha)
    storage = get_storage()
    document = Document(
        id=uuid.uuid4(),
        workspace_id=ctx.workspace_id,
        original_filename=checked.safe_filename,
        content_type=checked.content_type,
        size_bytes=len(data),
        sha256=sha,
        page_count=checked.page_count,
        storage_backend=storage.name,
        storage_key="pending",
        scan_status=scan_status,
        uploaded_by=ctx.user.id,
    )
    if target is None:
        target = Invoice(
            workspace_id=ctx.workspace_id,
            currency=ctx.workspace.default_currency,
            review_status=ReviewStatus.NEEDS_REVIEW.value,
            source="upload",
            created_by=ctx.user.id,
            field_sources={"currency": "default"},
            field_confidence={},
            extraction_warnings=[],
            description=f"Uploaded from {checked.safe_filename}",
        )
        db.add(target)
        db.flush()
    document.invoice_id = target.id
    db.add(document)
    db.flush()
    try:
        document.storage_key = storage.put(db, document.id, ctx.workspace_id, data)
    except (StorageError, OSError) as exc:
        db.rollback()
        log.exception("storing upload failed")
        raise HTTPException(status_code=503, detail="The file could not be stored. Try again later.") from exc

    if extract and target.review_status == ReviewStatus.NEEDS_REVIEW.value:
        queue_extraction(document)
    audit.record(
        db,
        "document.uploaded",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="document",
        target_id=document.id,
        details={"invoice_id": str(target.id), "size": len(data), "type": checked.content_type},
        ip_address=ctx.ip,
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        if storage.name != "database":
            with contextlib.suppress(StorageError, OSError):
                storage.delete(db, document.id, document.storage_key)
        raise
    return {
        "document": _document_out(document),
        "invoice_id": str(target.id),
        "duplicate_files": same_file,
        "extraction": {
            "status": document.extraction_status,
            "message": document.extraction_error or None,
        },
    }


@router.get("/documents")
def list_documents(
    unattached: bool = False,
    extraction_status: str | None = Query(None, max_length=20),
    page: int = Query(1, ge=1, le=10_000),
    page_size: int = Query(50, ge=1, le=200),
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Document).where(Document.workspace_id == ctx.workspace_id)
    if unattached:
        stmt = stmt.where(Document.invoice_id.is_(None))
    if extraction_status:
        stmt = stmt.where(Document.extraction_status == extraction_status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    docs = db.scalars(
        stmt.order_by(Document.created_at.desc()).limit(page_size).offset((page - 1) * page_size)
    ).all()
    return {"total": total, "items": [_document_out(d) for d in docs]}


@router.get("/documents/{document_id}")
def get_document(
    document_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)
) -> dict[str, Any]:
    d = get_scoped(db, Document, document_id, ctx, "Document")
    out = _document_out(d)
    out["extraction_result"] = d.extraction_result
    return out


@router.get("/documents/{document_id}/download")
def download_document(
    document_id: uuid.UUID,
    disposition: Literal["attachment", "inline"] = "attachment",
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> Response:
    """Streams the original file to an authenticated member of the owning workspace. There is no public
    or pre-signed URL."""
    d = get_scoped(db, Document, document_id, ctx, "Document")
    try:
        data = get_storage(d.storage_backend).get(db, d.id, d.storage_key)
    except StorageError:
        raise HTTPException(status_code=404, detail="The stored file is missing.") from None
    ascii_name = "".join(
        c if c.isascii() and c.isprintable() and c not in '"\\' else "_" for c in d.original_filename
    )
    return Response(
        content=data,
        media_type=d.content_type,
        headers={
            "Content-Disposition": f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(d.original_filename)}",
            "Content-Security-Policy": "sandbox; default-src 'none'; img-src 'self'; style-src 'unsafe-inline'",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/documents/{document_id}/extract")
def reextract(
    document_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = Depends(require_role(Role.EDITOR)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    enforce(request, "extract", limit=20, window_seconds=600, subject=str(ctx.user.id))
    d = get_scoped(db, Document, document_id, ctx, "Document")
    if d.extraction_status in (ExtractionStatus.QUEUED.value, ExtractionStatus.PROCESSING.value):
        raise HTTPException(status_code=409, detail="Extraction is already in progress.")
    if d.invoice_id:
        invoice = db.get(Invoice, d.invoice_id)
        if invoice is not None and invoice.review_status == ReviewStatus.CONFIRMED.value:
            raise HTTPException(
                status_code=409, detail="The invoice is already confirmed. Reopen it for review first."
            )
    d.extraction_attempts = 0
    queue_extraction(d)
    audit.record(
        db,
        "document.extraction_requested",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="document",
        target_id=d.id,
        ip_address=ctx.ip,
    )
    db.commit()
    return _document_out(d)


@router.post("/documents/{document_id}/attach")
def attach_document(
    document_id: uuid.UUID,
    body: AttachIn,
    ctx: WorkspaceContext = Depends(require_role(Role.EDITOR)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    d = get_scoped(db, Document, document_id, ctx, "Document")
    if body.invoice_id is not None:
        get_scoped(db, Invoice, body.invoice_id, ctx, "Invoice")
    d.invoice_id = body.invoice_id
    audit.record(
        db,
        "document.attached",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="document",
        target_id=d.id,
        details={"invoice_id": str(body.invoice_id) if body.invoice_id else None},
        ip_address=ctx.ip,
    )
    db.commit()
    return _document_out(d)


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.ADMIN)),
    db: Session = Depends(get_db),
) -> Response:
    d = get_scoped(db, Document, document_id, ctx, "Document")
    try:
        get_storage(d.storage_backend).delete(db, d.id, d.storage_key)
    except (StorageError, OSError):
        log.warning("stored file for document %s could not be deleted", d.id)
    audit.record(
        db,
        "document.deleted",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="document",
        target_id=d.id,
        details={"filename": d.original_filename},
        ip_address=ctx.ip,
    )
    db.delete(d)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/extraction/status")
def extraction_status(ctx: WorkspaceContext = Depends(workspace_context)) -> dict[str, Any]:
    return provider_status()
