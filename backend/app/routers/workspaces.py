"""Workspaces, settings, memberships, categories and the audit log."""

from __future__ import annotations

import re
import uuid
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import WorkspaceContext, get_current_user, get_scoped, require_role, workspace_context
from app.models import ROLE_RANK, AuditEvent, Category, Invoice, Membership, Role, User, Workspace
from app.ratelimit import client_ip, enforce
from app.schemas import WorkspaceOut
from app.security import verify_password
from app.services import audit, money
from app.services.workspaces import create_workspace, purge_workspace_files

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


def _currency(v: str) -> str:
    v = v.strip().upper()
    if not money.is_currency(v):
        raise ValueError("Unsupported currency code")
    return v


def _tz(v: str) -> str:
    try:
        ZoneInfo(v)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Unknown time zone") from exc
    return v


class WorkspaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    default_currency: str = Field(default="GBP", min_length=3, max_length=3)
    timezone: str = Field(default="UTC", max_length=64)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Name cannot be blank")
        return v

    @field_validator("default_currency")
    @classmethod
    def _c(cls, v: str) -> str:
        return _currency(v)

    @field_validator("timezone")
    @classmethod
    def _t(cls, v: str) -> str:
        return _tz(v)


class WorkspacePatch(BaseModel):
    """Partial update: only the fields that are sent change."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    default_currency: str | None = Field(default=None, min_length=3, max_length=3)
    timezone: str | None = Field(default=None, max_length=64)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = " ".join(v.split())
        if not v:
            raise ValueError("Name cannot be blank")
        return v

    @field_validator("default_currency")
    @classmethod
    def _c(cls, v: str | None) -> str | None:
        return None if v is None else _currency(v)

    @field_validator("timezone")
    @classmethod
    def _t(cls, v: str | None) -> str | None:
        return None if v is None else _tz(v)


class MemberIn(BaseModel):
    email: EmailStr
    role: Role = Role.VIEWER


class RoleIn(BaseModel):
    role: Role


class TransferIn(BaseModel):
    user_id: uuid.UUID


class DeleteWorkspaceIn(BaseModel):
    confirm_name: str = Field(max_length=120)
    password: str = Field(min_length=1, max_length=200)


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    color: str = Field(default="#6366f1", pattern=r"^#[0-9a-fA-F]{6}$")

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Name cannot be blank")
        return v


@router.get("", response_model=list[WorkspaceOut])
def list_workspaces(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[WorkspaceOut]:
    rows = db.execute(
        select(Workspace, Membership.role)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .where(Membership.user_id == user.id)
        .order_by(Workspace.created_at)
    ).all()
    return [WorkspaceOut.of(w, role) for w, role in rows]


@router.post("", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
def create(
    body: WorkspaceIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> WorkspaceOut:
    enforce(request, "create-workspace", limit=10, window_seconds=3600, subject=str(user.id))
    owned = db.scalar(
        select(func.count()).where(Membership.user_id == user.id, Membership.role == Role.OWNER.value)
    )
    if (owned or 0) >= 20:
        raise HTTPException(status_code=409, detail="You can own at most 20 workspaces.")
    workspace = create_workspace(db, user, body.name, body.description, body.default_currency)
    workspace.timezone = body.timezone
    audit.record(
        db, "workspace.created", workspace_id=workspace.id, user_id=user.id, ip_address=client_ip(request)
    )
    db.commit()
    return WorkspaceOut.of(workspace, Role.OWNER.value)


@router.get("/{workspace_id}", response_model=WorkspaceOut)
def get_workspace(
    ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)
) -> WorkspaceOut:
    db.execute(update(User).where(User.id == ctx.user.id).values(last_workspace_id=ctx.workspace_id))
    db.commit()
    return WorkspaceOut.of(ctx.workspace, ctx.role.value)


@router.patch("/{workspace_id}", response_model=WorkspaceOut)
def update_workspace(
    body: WorkspacePatch,
    ctx: WorkspaceContext = Depends(require_role(Role.ADMIN)),
    db: Session = Depends(get_db),
) -> WorkspaceOut:
    workspace = db.merge(ctx.workspace)
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    for key, value in changes.items():
        setattr(workspace, key, value)
    audit.record(
        db,
        "workspace.updated",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        ip_address=ctx.ip,
        details={k: v for k, v in changes.items() if k != "description"},
    )
    db.commit()
    return WorkspaceOut.of(workspace, ctx.role.value)


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workspace(
    body: DeleteWorkspaceIn,
    ctx: WorkspaceContext = Depends(require_role(Role.OWNER)),
    db: Session = Depends(get_db),
) -> Response:
    if body.confirm_name != ctx.workspace.name:
        raise HTTPException(status_code=400, detail="Type the workspace name exactly to confirm deletion.")
    if not verify_password(body.password, ctx.user.password_hash):
        raise HTTPException(status_code=400, detail="Password is incorrect.")
    audit.record(
        db,
        "workspace.deleted",
        user_id=ctx.user.id,
        ip_address=ctx.ip,
        details={"workspace_id": str(ctx.workspace_id), "name": ctx.workspace.name},
    )
    purge_workspace_files(db, ctx.workspace_id)
    db.delete(db.merge(ctx.workspace))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- members


def _member_out(m: Membership, u: User) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "user_id": str(u.id),
        "email": u.email,
        "full_name": u.full_name,
        "role": m.role,
        "created_at": m.created_at.isoformat(),
    }


@router.get("/{workspace_id}/members")
def list_members(
    ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    rows = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.workspace_id == ctx.workspace_id)
        .order_by(Membership.created_at)
    ).all()
    return [_member_out(m, u) for m, u in rows]


def _can_assign(ctx: WorkspaceContext, role: Role) -> bool:
    if role == Role.OWNER:
        return False  # use transfer-ownership
    if ctx.role == Role.OWNER:
        return True
    return ROLE_RANK[role] < ROLE_RANK[Role.ADMIN]  # admins manage editors and viewers


@router.post("/{workspace_id}/members", status_code=status.HTTP_201_CREATED)
def add_member(
    body: MemberIn,
    request: Request,
    ctx: WorkspaceContext = Depends(require_role(Role.ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    enforce(request, "add-member", limit=30, window_seconds=3600, subject=str(ctx.user.id))
    if not _can_assign(ctx, body.role):
        raise HTTPException(status_code=403, detail="You cannot assign that role.")
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    if user is None:
        raise HTTPException(
            status_code=404,
            detail="No account uses that email. Ask the person to register first, then add them.",
        )
    if db.scalar(
        select(Membership).where(Membership.workspace_id == ctx.workspace_id, Membership.user_id == user.id)
    ):
        raise HTTPException(status_code=409, detail="That user is already a member.")
    membership = Membership(workspace_id=ctx.workspace_id, user_id=user.id, role=body.role.value)
    db.add(membership)
    audit.record(
        db,
        "member.added",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="user",
        target_id=user.id,
        details={"role": body.role.value},
        ip_address=ctx.ip,
    )
    db.commit()
    return _member_out(membership, user)


def _get_membership(db: Session, ctx: WorkspaceContext, membership_id: uuid.UUID) -> Membership:
    m = db.scalar(
        select(Membership).where(Membership.id == membership_id, Membership.workspace_id == ctx.workspace_id)
    )
    if m is None:
        raise HTTPException(status_code=404, detail="Member not found")
    return m


@router.patch("/{workspace_id}/members/{membership_id}")
def change_role(
    membership_id: uuid.UUID,
    body: RoleIn,
    ctx: WorkspaceContext = Depends(require_role(Role.ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    m = _get_membership(db, ctx, membership_id)
    if m.user_id == ctx.user.id:
        raise HTTPException(status_code=400, detail="You cannot change your own role.")
    if (
        m.role == Role.OWNER.value
        or not _can_assign(ctx, body.role)
        or (ctx.role != Role.OWNER and ROLE_RANK[Role(m.role)] >= ROLE_RANK[Role.ADMIN])
    ):
        raise HTTPException(status_code=403, detail="You cannot change this member's role.")
    old, m.role = m.role, body.role.value
    audit.record(
        db,
        "member.role_changed",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="user",
        target_id=m.user_id,
        details={"from": old, "to": m.role},
        ip_address=ctx.ip,
    )
    db.commit()
    user = db.get(User, m.user_id)
    assert user is not None
    return _member_out(m, user)


@router.delete("/{workspace_id}/members/{membership_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    membership_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> Response:
    m = _get_membership(db, ctx, membership_id)
    leaving = m.user_id == ctx.user.id
    if m.role == Role.OWNER.value:
        raise HTTPException(status_code=400, detail="The owner cannot be removed. Transfer ownership first.")
    if not leaving and (
        not ctx.at_least(Role.ADMIN)
        or (ctx.role != Role.OWNER and ROLE_RANK[Role(m.role)] >= ROLE_RANK[Role.ADMIN])
    ):
        raise HTTPException(status_code=403, detail="You cannot remove this member.")
    db.delete(m)
    audit.record(
        db,
        "member.left" if leaving else "member.removed",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="user",
        target_id=m.user_id,
        ip_address=ctx.ip,
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{workspace_id}/transfer-ownership")
def transfer_ownership(
    body: TransferIn, ctx: WorkspaceContext = Depends(require_role(Role.OWNER)), db: Session = Depends(get_db)
) -> dict[str, str]:
    target = db.scalar(
        select(Membership).where(
            Membership.workspace_id == ctx.workspace_id, Membership.user_id == body.user_id
        )
    )
    if target is None or target.user_id == ctx.user.id:
        raise HTTPException(status_code=404, detail="Member not found")
    target.role = Role.OWNER.value
    db.merge(ctx.membership).role = Role.ADMIN.value
    audit.record(
        db,
        "workspace.ownership_transferred",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="user",
        target_id=body.user_id,
        ip_address=ctx.ip,
    )
    db.commit()
    return {"message": "Ownership transferred. You are now an administrator."}


# --------------------------------------------------------------------------- categories


def _category_out(c: Category, count: int = 0) -> dict[str, Any]:
    return {"id": str(c.id), "name": c.name, "color": c.color, "invoice_count": count}


@router.get("/{workspace_id}/categories")
def list_categories(
    ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    counts = dict(
        db.execute(
            select(Invoice.category_id, func.count())
            .where(Invoice.workspace_id == ctx.workspace_id, Invoice.category_id.is_not(None))
            .group_by(Invoice.category_id)
        )
        .tuples()
        .all()
    )
    cats = db.scalars(
        select(Category).where(Category.workspace_id == ctx.workspace_id).order_by(func.lower(Category.name))
    )
    return [_category_out(c, counts.get(c.id, 0)) for c in cats]


@router.post("/{workspace_id}/categories", status_code=status.HTTP_201_CREATED)
def create_category(
    body: CategoryIn,
    ctx: WorkspaceContext = Depends(require_role(Role.EDITOR)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if (db.scalar(select(func.count()).where(Category.workspace_id == ctx.workspace_id)) or 0) >= 200:
        raise HTTPException(status_code=409, detail="A workspace can have at most 200 categories.")
    cat = Category(workspace_id=ctx.workspace_id, name=body.name, color=body.color.lower())
    db.add(cat)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A category with that name already exists.") from None
    audit.record(
        db,
        "category.created",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="category",
        target_id=cat.id,
        ip_address=ctx.ip,
    )
    db.commit()
    return _category_out(cat)


@router.patch("/{workspace_id}/categories/{category_id}")
def update_category(
    category_id: uuid.UUID,
    body: CategoryIn,
    ctx: WorkspaceContext = Depends(require_role(Role.EDITOR)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cat = get_scoped(db, Category, category_id, ctx, "Category")
    cat.name, cat.color = body.name, body.color.lower()
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A category with that name already exists.") from None
    db.commit()
    return _category_out(cat)


@router.delete("/{workspace_id}/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(
    category_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.ADMIN)),
    db: Session = Depends(get_db),
) -> Response:
    cat = get_scoped(db, Category, category_id, ctx, "Category")
    db.delete(cat)  # invoices keep existing; their category becomes empty (ON DELETE SET NULL)
    audit.record(
        db,
        "category.deleted",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        details={"name": cat.name},
        ip_address=ctx.ip,
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- audit log

_SAFE_ACTION = re.compile(r"^[a-z_.]{1,80}$")


@router.get("/{workspace_id}/activity")
def activity(
    limit: int = Query(30, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Recent workspace activity. Visible to all members; IP addresses only to admins."""
    rows = db.execute(
        select(AuditEvent, User.email, User.full_name)
        .outerjoin(User, User.id == AuditEvent.user_id)
        .where(AuditEvent.workspace_id == ctx.workspace_id)
        .order_by(AuditEvent.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    show_ip = ctx.at_least(Role.ADMIN)
    return {
        "items": [
            {
                "id": str(e.id),
                "action": e.action if _SAFE_ACTION.match(e.action) else "other",
                "actor": name or email or "System",
                "target_type": e.target_type,
                "target_id": e.target_id,
                "details": e.details,
                "ip_address": e.ip_address if show_ip else None,
                "created_at": e.created_at.isoformat(),
            }
            for e, email, name in rows
        ]
    }
