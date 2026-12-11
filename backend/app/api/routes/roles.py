# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, has_any_project_permission
from app.core.permissions import ALL_PERMISSIONS
from app.db.session import get_db
from app.models.project import ProjectMember
from app.models.role import Role
from app.models.user import User
from app.schemas import RoleCreate, RoleRead, RoleUpdate
from app.services.audit import record_audit_event

router = APIRouter(prefix="/api/v1/roles", tags=["roles"])


def _normalize_permissions(raw: dict[str, bool]) -> dict[str, bool]:
    return {perm: bool(raw.get(perm, False)) for perm in ALL_PERMISSIONS}


@router.get("", response_model=list[RoleRead])
async def list_roles(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[RoleRead]:
    """List RBAC roles."""
    rows = (await db.scalars(select(Role).order_by(Role.created_at.asc()))).all()
    return [RoleRead.model_validate(r) for r in rows]


@router.post("", response_model=RoleRead, status_code=status.HTTP_201_CREATED)
async def create_role(
    payload: RoleCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RoleRead:
    """Create a custom RBAC role (Superadmin / roles.manage only)."""
    if not current_user.is_superadmin and not has_any_project_permission(current_user, "roles.manage"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions to manage roles")

    dup = await db.scalar(select(Role).where(Role.name == payload.name))
    if dup:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Role name already exists")

    role = Role(
        name=payload.name,
        description=payload.description,
        is_system=False,
        permissions=_normalize_permissions(payload.permissions),
    )
    db.add(role)
    await db.flush()

    await record_audit_event(
        db,
        action="ROLE_CREATED",
        resource_type="role",
        resource_id=str(role.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        details={"role_name": role.name},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    await db.refresh(role)
    return RoleRead.model_validate(role)


@router.patch("/{role_id}", response_model=RoleRead)
async def update_role(
    role_id: uuid.UUID,
    payload: RoleUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RoleRead:
    """Update a custom or non-Superadmin role's permissions."""
    if not current_user.is_superadmin and not has_any_project_permission(current_user, "roles.manage"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions to manage roles")

    role = await db.scalar(select(Role).where(Role.id == role_id))
    if not role:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found")
    if role.name == "Superadmin":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot modify Superadmin role")

    if payload.name is not None:
        role.name = payload.name
    if payload.description is not None:
        role.description = payload.description
    if payload.permissions is not None:
        role.permissions = _normalize_permissions(payload.permissions)

    await record_audit_event(
        db,
        action="ROLE_UPDATED",
        resource_type="role",
        resource_id=str(role.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        details={"role_name": role.name},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    await db.refresh(role)
    return RoleRead.model_validate(role)


@router.delete("/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_role(
    role_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete an unassigned custom role (system roles are protected)."""
    if not current_user.is_superadmin and not has_any_project_permission(current_user, "roles.manage"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions to manage roles")

    role = await db.scalar(select(Role).where(Role.id == role_id))
    if not role:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found")
    if role.is_system:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="System roles cannot be deleted")

    assigned = await db.scalar(select(ProjectMember.id).where(ProjectMember.role_id == role_id))
    if assigned:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Role is still assigned to project members")

    await db.delete(role)
    await record_audit_event(
        db,
        action="ROLE_DELETED",
        resource_type="role",
        resource_id=str(role_id),
        user_id=current_user.id,
        actor_email=current_user.email,
        details={"role_name": role.name},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
