"""Private document storage.

Files are stored under random keys (never the user's filename) and are only ever returned through the
authenticated, workspace-scoped download endpoint. No backend exposes a public URL.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import DocumentBlob


class StorageError(RuntimeError):
    pass


class Storage(Protocol):
    name: str

    def put(self, db: Session, document_id: uuid.UUID, workspace_id: uuid.UUID, data: bytes) -> str: ...

    def get(self, db: Session, document_id: uuid.UUID, key: str) -> bytes: ...

    def delete(self, db: Session, document_id: uuid.UUID, key: str) -> None: ...


class DatabaseStorage:
    """Stores bytes in PostgreSQL (``document_blobs``). Durable wherever the database is."""

    name = "database"

    def put(self, db: Session, document_id: uuid.UUID, workspace_id: uuid.UUID, data: bytes) -> str:
        db.add(DocumentBlob(document_id=document_id, data=data))
        return f"db:{document_id}"

    def get(self, db: Session, document_id: uuid.UUID, key: str) -> bytes:
        blob = db.get(DocumentBlob, document_id)
        if blob is None:
            raise StorageError("Stored file is missing")
        return bytes(blob.data)

    def delete(self, db: Session, document_id: uuid.UUID, key: str) -> None:
        blob = db.get(DocumentBlob, document_id)
        if blob is not None:
            db.delete(blob)


class LocalStorage:
    """Stores bytes on a local directory. Use a persistent volume - container disks are often ephemeral."""

    name = "local"

    def __init__(self, root: str) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise StorageError("Invalid storage key")
        return path

    def put(self, db: Session, document_id: uuid.UUID, workspace_id: uuid.UUID, data: bytes) -> str:
        key = f"{workspace_id}/{uuid.uuid4().hex}"
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(path)
        return key

    def get(self, db: Session, document_id: uuid.UUID, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise StorageError("Stored file is missing")
        return path.read_bytes()

    def delete(self, db: Session, document_id: uuid.UUID, key: str) -> None:
        path = self._path(key)
        path.unlink(missing_ok=True)


class S3Storage:
    """Private S3-compatible bucket (AWS S3, Cloudflare R2, Backblaze B2, MinIO...). Objects are written
    with no ACL, so they stay private; the app streams them to authorised users itself."""

    name = "s3"

    def __init__(self, client: Any | None = None) -> None:
        s = get_settings()
        self.bucket = s.s3_bucket or ""
        self.prefix = s.s3_prefix
        if client is None:
            try:
                import boto3  # optional dependency: pip install ".[s3]"
            except ImportError as exc:  # pragma: no cover - depends on install
                raise StorageError("STORAGE_BACKEND=s3 needs boto3 (pip install '.[s3]')") from exc
            client = boto3.client(
                "s3",
                region_name=s.s3_region,
                endpoint_url=s.s3_endpoint_url,
                aws_access_key_id=s.s3_access_key_id,
                aws_secret_access_key=s.s3_secret_access_key,
            )
        self.client = client

    def put(self, db: Session, document_id: uuid.UUID, workspace_id: uuid.UUID, data: bytes) -> str:
        key = f"{self.prefix}{workspace_id}/{uuid.uuid4().hex}"
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType="application/octet-stream",
            ServerSideEncryption="AES256",
        )
        return key

    def get(self, db: Session, document_id: uuid.UUID, key: str) -> bytes:
        try:
            obj = self.client.get_object(Bucket=self.bucket, Key=key)
            return bytes(obj["Body"].read())
        except Exception as exc:
            raise StorageError("Stored file could not be read") from exc

    def delete(self, db: Session, document_id: uuid.UUID, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)


_override: Storage | None = None


def set_storage_override(storage: Storage | None) -> None:
    """Tests use this to inject a storage backend."""
    global _override
    _override = storage


def get_storage(name: str | None = None) -> Storage:
    if _override is not None and (name is None or name == _override.name):
        return _override
    s = get_settings()
    name = name or s.storage_backend
    if name == "database":
        return DatabaseStorage()
    if name == "local":
        return LocalStorage(s.local_storage_dir)
    if name == "s3":
        return S3Storage()
    raise StorageError(f"Unknown storage backend {name!r}")
