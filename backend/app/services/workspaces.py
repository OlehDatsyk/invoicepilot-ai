"""Workspace lifecycle helpers."""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Category, Document, Membership, Role, User, Workspace
from app.services.storage import StorageError, get_storage

log = logging.getLogger(__name__)

DEFAULT_CATEGORIES = [
    ("Software & subscriptions", "#6366f1"),
    ("Office & supplies", "#0ea5e9"),
    ("Travel", "#f59e0b"),
    ("Utilities", "#10b981"),
    ("Professional services", "#8b5cf6"),
    ("Rent", "#ef4444"),
]


def create_workspace(
    db: Session, user: User, name: str, description: str = "", default_currency: str = "GBP"
) -> Workspace:
    workspace = Workspace(
        name=name, description=description, created_by=user.id, default_currency=default_currency
    )
    db.add(workspace)
    db.flush()
    db.add(Membership(workspace_id=workspace.id, user_id=user.id, role=Role.OWNER.value))
    for cat_name, color in DEFAULT_CATEGORIES:
        db.add(Category(workspace_id=workspace.id, name=cat_name, color=color))
    user.last_workspace_id = workspace.id
    return workspace


def purge_workspace_files(db: Session, workspace_id: uuid.UUID) -> None:
    """Delete stored files kept outside PostgreSQL before the workspace rows cascade away."""
    rows = db.execute(
        select(Document.id, Document.storage_backend, Document.storage_key).where(
            Document.workspace_id == workspace_id, Document.storage_backend != "database"
        )
    ).all()
    for doc_id, backend, key in rows:
        try:
            get_storage(backend).delete(db, doc_id, key)
        except (StorageError, OSError):
            log.warning("could not delete stored file for document %s", doc_id)
