# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.permissions import ALL_PERMISSIONS
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.project import ProjectMember
from app.models.user import User

bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Authenticate caller from Bearer JWT and load active project memberships."""
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(payload["sub"])
    except (ValueError, KeyError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )

    stmt = (
        select(User)
        .options(
            selectinload(User.memberships).selectinload(ProjectMember.project),
            selectinload(User.memberships).selectinload(ProjectMember.role),
        )
        .where(User.id == user_id)
    )
    user = await db.scalar(stmt)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or missing",
        )
    return user


def get_effective_permissions(user: User, project_id: uuid.UUID) -> dict[str, bool]:
    """Return effective RBAC permissions for a user inside a specific project."""
    if user.is_superadmin:
        return {perm: True for perm in ALL_PERMISSIONS}
    for membership in user.memberships:
        if membership.project_id == project_id and membership.role:
            return dict(membership.role.permissions or {})
    return {}


def has_any_project_permission(user: User, permission: str) -> bool:
    if user.is_superadmin:
        return True
    return any((m.role and m.role.permissions.get(permission, False)) for m in user.memberships)


async def require_project_access(
    project_id: uuid.UUID,
    user: User,
    required_permission: str | None = None,
) -> None:
    """Enforce strict project isolation and optional granular permission check."""
    if user.is_superadmin:
        return
    membership = next((m for m in user.memberships if m.project_id == project_id), None)
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied for this project",
        )
    if required_permission and not (membership.role and membership.role.permissions.get(required_permission, False)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing required permission: {required_permission}",
        )
