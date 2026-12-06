"""Shared API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models import User, Workspace


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    full_name: str
    last_workspace_id: uuid.UUID | None = None
    created_at: datetime


def user_out(user: User) -> UserOut:
    return UserOut.model_validate(user)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth token type, not a secret
    expires_in: int
    user: UserOut


class WorkspaceOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    default_currency: str
    timezone: str
    role: str
    created_at: datetime

    @classmethod
    def of(cls, w: Workspace, role: str) -> WorkspaceOut:
        return cls(
            id=w.id,
            name=w.name,
            description=w.description,
            default_currency=w.default_currency,
            timezone=w.timezone,
            role=role,
            created_at=w.created_at,
        )


class NameDescription(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Name cannot be blank")
        return v
