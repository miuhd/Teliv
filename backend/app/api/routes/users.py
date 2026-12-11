# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user, has_any_project_permission, require_project_access
from app.api.routes.auth import _serialize_user_with_memberships
from app.core.security import hash_password
from app.db.session import get_db
from app.models.project import ProjectMember
from app.models.role import Role
from app.models.user import User
from app.schemas import UserCreate, UserUpdate, UserWithMemberships
from app.services.audit import record_audit_event

router = APIRouter(prefix="/api/v1/users", tags=["users"])


@router.get("", response_model=list[UserWithMemberships])
async def list_users(
    project_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[UserWithMemberships]:
    """List users scoped to global admin privileges or shared projects."""
    is_global_mgr = current_user.is_superadmin or has_any_project_permission(current_user, "users.manage")
    is_project_mgr = has_any_project_permission(current_user, "users.create_project_scope")

    if not is_global_mgr and not is_project_mgr:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions to list users")

    stmt = (
        select(User)
        .options(
            selectinload(User.memberships).selectinload(ProjectMember.project),
            selectinload(User.memberships).selectinload(ProjectMember.role),
        )
        .order_by(User.created_at.asc())
    )
    if project_id is not None:
        await require_project_access(project_id, current_user)
        stmt = stmt.join(ProjectMember, ProjectMember.user_id == User.id).where(ProjectMember.project_id == project_id)
    elif not is_global_mgr:
        caller_project_ids = [m.project_id for m in current_user.memberships]
        if not caller_project_ids:
            return []
        stmt = (
            stmt.join(ProjectMember, ProjectMember.user_id == User.id)
            .where(ProjectMember.project_id.in_(caller_project_ids))
            .distinct()
        )

    users = (await db.scalars(stmt)).all()
    return [_serialize_user_with_memberships(u) for u in users]


@router.post("", response_model=UserWithMemberships, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserWithMemberships:
    """Create a user globally (Superadmin) or inside an assigned Project (Project Manager)."""
    is_global_mgr = current_user.is_superadmin or has_any_project_permission(current_user, "users.manage")
    is_project_mgr = has_any_project_permission(current_user, "users.create_project_scope")

    if not is_global_mgr and not is_project_mgr:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions to create users")

    if not is_global_mgr:
        if payload.is_superadmin:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot create Superadmin user")
        if not payload.project_id or not payload.role_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="project_id and role_id are required for project-scoped user creation",
            )
        await require_project_access(payload.project_id, current_user, "users.create_project_scope")

    existing = await db.scalar(select(User).where(User.email == payload.email.lower()))
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    if payload.role_id is not None:
        role = await db.scalar(select(Role).where(Role.id == payload.role_id))
        if not role:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found")
        if not is_global_mgr and (role.permissions.get("roles.manage") or role.permissions.get("users.manage")):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot assign privileged role from project scope",
            )

    user = User(
        email=payload.email.lower(),
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        is_superadmin=payload.is_superadmin if current_user.is_superadmin else False,
        is_active=True,
    )
    db.add(user)
    await db.flush()

    if payload.project_id and payload.role_id:
        db.add(ProjectMember(project_id=payload.project_id, user_id=user.id, role_id=payload.role_id))
        await db.flush()

    await record_audit_event(
        db,
        action="USER_CREATED",
        resource_type="user",
        resource_id=str(user.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=payload.project_id,
        details={"created_email": user.email, "full_name": user.full_name},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()

    reloaded = await db.scalar(
        select(User)
        .options(
            selectinload(User.memberships).selectinload(ProjectMember.project),
            selectinload(User.memberships).selectinload(ProjectMember.role),
        )
        .where(User.id == user.id)
    )
    return _serialize_user_with_memberships(reloaded)


@router.patch("/{user_id}", response_model=UserWithMemberships)
async def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserWithMemberships:
    """Update a user's display name, active status, or password."""
    is_global_mgr = current_user.is_superadmin or has_any_project_permission(current_user, "users.manage")
    is_project_mgr = has_any_project_permission(current_user, "users.create_project_scope")
    if not is_global_mgr and not is_project_mgr:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")

    target = await db.scalar(
        select(User)
        .options(
            selectinload(User.memberships).selectinload(ProjectMember.project),
            selectinload(User.memberships).selectinload(ProjectMember.role),
        )
        .where(User.id == user_id)
    )
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if not is_global_mgr:
        caller_pids = {
            m.project_id
            for m in current_user.memberships
            if m.role and m.role.permissions.get("users.create_project_scope")
        }
        target_pids = {m.project_id for m in target.memberships}
        if target.is_superadmin or not (caller_pids & target_pids):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is outside your project scope")

    if payload.full_name is not None:
        target.full_name = payload.full_name
    if payload.is_active is not None:
        target.is_active = payload.is_active
    if payload.password is not None:
        target.password_hash = hash_password(payload.password)

    await record_audit_event(
        db,
        action="USER_UPDATED",
        resource_type="user",
        resource_id=str(target.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=target.memberships[0].project_id if target.memberships else None,
        details={"target_email": target.email, "is_active": target.is_active},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    await db.refresh(target)
    return _serialize_user_with_memberships(target)
