# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user
from app.core.permissions import ALL_PERMISSIONS
from app.core.security import create_access_token, verify_password
from app.db.session import get_db
from app.models.project import ProjectMember
from app.models.user import User
from app.schemas import LoginRequest, ProjectMembershipBrief, TokenResponse, UserWithMemberships
from app.services.audit import record_audit_event

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _serialize_user_with_memberships(user: User) -> UserWithMemberships:
    memberships = [
        ProjectMembershipBrief(
            project_id=m.project_id,
            project_name=m.project.name,
            project_slug=m.project.slug,
            role_id=m.role_id,
            role_name=m.role.name,
            permissions={perm: True for perm in ALL_PERMISSIONS} if user.is_superadmin else dict(m.role.permissions or {}),
        )
        for m in user.memberships
        if m.project and m.role
    ]
    return UserWithMemberships(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_superadmin=user.is_superadmin,
        is_active=user.is_active,
        created_at=user.created_at,
        memberships=memberships,
    )


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    """Authenticate email/password and issue a signed JWT."""
    stmt = (
        select(User)
        .options(
            selectinload(User.memberships).selectinload(ProjectMember.project),
            selectinload(User.memberships).selectinload(ProjectMember.role),
        )
        .where(User.email == payload.email.lower())
    )
    user = await db.scalar(stmt)
    if not user or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    token = create_access_token(subject=str(user.id), is_superadmin=user.is_superadmin)
    first_project_id = user.memberships[0].project_id if user.memberships else None
    client_ip = request.client.host if request.client else ""
    await record_audit_event(
        db,
        action="USER_LOGIN",
        resource_type="user",
        resource_id=str(user.id),
        user_id=user.id,
        actor_email=user.email,
        project_id=first_project_id,
        details={"email": user.email},
        ip_address=client_ip,
    )
    await db.commit()
    return TokenResponse(access_token=token, user=_serialize_user_with_memberships(user))


@router.get("/me", response_model=UserWithMemberships)
async def me(current_user: User = Depends(get_current_user)) -> UserWithMemberships:
    """Return authenticated user profile and scoped project memberships."""
    return _serialize_user_with_memberships(current_user)
