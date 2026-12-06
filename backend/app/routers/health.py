"""Liveness/readiness probes and non-secret system status."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import __version__
from app.config import get_settings
from app.db import get_db
from app.extraction.pipeline import provider_status
from app.models import Document, ExtractionStatus

router = APIRouter(prefix="/api/health", tags=["health"])


@router.get("")
def liveness() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.get("/ready")
def readiness(db: Session = Depends(get_db)) -> JSONResponse:
    s = get_settings()
    checks: dict[str, Any] = {}
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"error: {type(exc).__name__}"
        return JSONResponse({"status": "unavailable", "checks": checks}, status_code=503)
    healthy = True
    try:
        checks["migration"] = db.scalar(text("SELECT version_num FROM alembic_version"))
    except Exception:
        db.rollback()
        checks["migration"] = "missing"
        healthy = False
    if healthy:
        queued = (
            db.scalar(select(func.count()).where(Document.extraction_status == ExtractionStatus.QUEUED.value))
            or 0
        )
        checks["extraction_queue"] = int(queued)
    status = provider_status()
    checks["extraction"] = {"provider": status["provider"], "mode": status["mode"]}
    checks["storage"] = s.storage_backend
    checks["malware_scanner"] = s.malware_scanner
    checks["embedded_worker"] = s.embedded_worker
    db.rollback()
    return JSONResponse(
        {"status": "ok" if healthy else "degraded", "checks": checks}, status_code=200 if healthy else 503
    )
