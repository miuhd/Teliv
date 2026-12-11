# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user, require_project_access
from app.db.session import get_db
from app.models.connection import Connection, ProjectConnection
from app.models.project import Project, ProjectMember
from app.models.role import Role
from app.models.user import User
from app.schemas import (
    ConnectionRead,
    ProjectConnectionSync,
    ProjectCreate,
    ProjectMemberAssign,
    ProjectMemberRead,
    ProjectRead,
    ProjectUpdate,
)
from app.services.audit import record_audit_event

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or f"project-{uuid.uuid4().hex[:6]}"


@router.get("", response_model=list[ProjectRead])
async def list_projects(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ProjectRead]:
    """List projects visible to the authenticated user."""
    if current_user.is_superadmin:
        rows = (await db.scalars(select(Project).order_by(Project.created_at.asc()))).all()
    else:
        member_project_ids = [m.project_id for m in current_user.memberships]
        if not member_project_ids:
            return []
        rows = (
            await db.scalars(
                select(Project).where(Project.id.in_(member_project_ids)).order_by(Project.created_at.asc())
            )
        ).all()
    return [ProjectRead.model_validate(r) for r in rows]


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProjectRead:
    """Create a new isolated project (Superadmin only)."""
    if not current_user.is_superadmin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only Superadmin can create projects")

    slug = _slugify(payload.slug or payload.name)
    dup = await db.scalar(select(Project).where((Project.name == payload.name) | (Project.slug == slug)))
    if dup:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Project name or slug already exists")

    project = Project(
        name=payload.name,
        slug=slug,
        description=payload.description,
        default_alert_emails=[str(e) for e in payload.default_alert_emails],
        created_by=current_user.id,
    )
    db.add(project)
    await db.flush()

    superadmin_role = await db.scalar(select(Role).where(Role.name == "Superadmin"))
    if superadmin_role:
        db.add(ProjectMember(project_id=project.id, user_id=current_user.id, role_id=superadmin_role.id))

    await record_audit_event(
        db,
        action="PROJECT_CREATED",
        resource_type="project",
        resource_id=str(project.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=project.id,
        details={"name": project.name, "slug": project.slug},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    await db.refresh(project)
    return ProjectRead.model_validate(project)


@router.get("/{project_id}", response_model=ProjectRead)
async def get_project(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProjectRead:
    """Fetch a single project after enforcing membership isolation."""
    await require_project_access(project_id, current_user)
    project = await db.scalar(select(Project).where(Project.id == project_id))
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return ProjectRead.model_validate(project)


@router.patch("/{project_id}", response_model=ProjectRead)
async def update_project(
    project_id: uuid.UUID,
    payload: ProjectUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProjectRead:
    """Update project metadata or default alert emails."""
    await require_project_access(project_id, current_user, "connections.map")
    project = await db.scalar(select(Project).where(Project.id == project_id))
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    if payload.name is not None:
        project.name = payload.name
    if payload.description is not None:
        project.description = payload.description
    if payload.default_alert_emails is not None:
        project.default_alert_emails = [str(e) for e in payload.default_alert_emails]
    if payload.is_active is not None:
        project.is_active = payload.is_active

    await record_audit_event(
        db,
        action="PROJECT_UPDATED",
        resource_type="project",
        resource_id=str(project.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=project.id,
        details={"name": project.name},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    await db.refresh(project)
    return ProjectRead.model_validate(project)


@router.get("/{project_id}/members", response_model=list[ProjectMemberRead])
async def list_project_members(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ProjectMemberRead]:
    """List members assigned to a project."""
    await require_project_access(project_id, current_user)
    rows = (
        await db.scalars(
            select(ProjectMember)
            .options(selectinload(ProjectMember.user), selectinload(ProjectMember.role))
            .where(ProjectMember.project_id == project_id)
            .order_by(ProjectMember.created_at.asc())
        )
    ).all()
    return [
        ProjectMemberRead(
            id=m.id,
            project_id=m.project_id,
            user_id=m.user_id,
            user_email=m.user.email,
            user_full_name=m.user.full_name,
            role_id=m.role_id,
            role_name=m.role.name,
            created_at=m.created_at,
        )
        for m in rows
    ]


@router.post("/{project_id}/members", response_model=ProjectMemberRead, status_code=status.HTTP_201_CREATED)
async def assign_project_member(
    project_id: uuid.UUID,
    payload: ProjectMemberAssign,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProjectMemberRead:
    """Assign or update a user's RBAC role inside a project."""
    if not current_user.is_superadmin:
        await require_project_access(project_id, current_user, "users.create_project_scope")

    target_user = await db.scalar(select(User).where(User.id == payload.user_id))
    target_role = await db.scalar(select(Role).where(Role.id == payload.role_id))
    if not target_user or not target_role:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User or role not found")

    if not current_user.is_superadmin and (
        target_role.permissions.get("roles.manage") or target_role.permissions.get("users.manage")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot assign privileged role without Superadmin access",
        )

    existing = await db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == payload.user_id,
        )
    )
    if existing:
        existing.role_id = payload.role_id
        member = existing
    else:
        member = ProjectMember(project_id=project_id, user_id=payload.user_id, role_id=payload.role_id)
        db.add(member)
    await db.flush()

    await record_audit_event(
        db,
        action="MEMBER_ASSIGNED",
        resource_type="project_member",
        resource_id=str(member.id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=project_id,
        details={"target_email": target_user.email, "role_name": target_role.name},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    return ProjectMemberRead(
        id=member.id,
        project_id=member.project_id,
        user_id=target_user.id,
        user_email=target_user.email,
        user_full_name=target_user.full_name,
        role_id=target_role.id,
        role_name=target_role.name,
        created_at=member.created_at,
    )


@router.delete("/{project_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_project_member(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Remove a user from a project."""
    if not current_user.is_superadmin:
        await require_project_access(project_id, current_user, "users.create_project_scope")

    member = await db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
    )
    if not member:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project member not found")

    await db.delete(member)
    await record_audit_event(
        db,
        action="MEMBER_REMOVED",
        resource_type="project_member",
        resource_id=str(user_id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=project_id,
        details={"removed_user_id": str(user_id)},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()


@router.get("/{project_id}/connections", response_model=list[ConnectionRead])
async def list_project_connections(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ConnectionRead]:
    """List connections mapped to this project."""
    await require_project_access(project_id, current_user)
    rows = (
        await db.scalars(
            select(Connection)
            .options(selectinload(Connection.project_mappings))
            .join(ProjectConnection, ProjectConnection.connection_id == Connection.id)
            .where(ProjectConnection.project_id == project_id)
            .order_by(Connection.name.asc())
        )
    ).all()
    return [
        ConnectionRead(
            id=c.id,
            name=c.name,
            category=c.category,
            connector_type=c.connector_type,
            is_stub=c.is_stub,
            config=c.config,
            secret_fields_set=list(c.secret_fields_set or []),
            project_ids=[m.project_id for m in c.project_mappings],
            last_tested_at=c.last_tested_at,
            last_test_status=c.last_test_status,
            last_test_message=c.last_test_message,
            created_at=c.created_at,
            updated_at=c.updated_at,
        )
        for c in rows
    ]


@router.put("/{project_id}/connections", response_model=list[ConnectionRead])
async def sync_project_connections(
    project_id: uuid.UUID,
    payload: ProjectConnectionSync,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ConnectionRead]:
    """Map or unmap connections for a project."""
    await require_project_access(project_id, current_user, "connections.map")
    project = await db.scalar(select(Project).where(Project.id == project_id))
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    await db.execute(delete(ProjectConnection).where(ProjectConnection.project_id == project_id))
    for cid in set(payload.connection_ids):
        conn = await db.scalar(select(Connection).where(Connection.id == cid))
        if not conn:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Connection {cid} not found")
        db.add(ProjectConnection(project_id=project_id, connection_id=cid))

    await record_audit_event(
        db,
        action="PROJECT_CONNECTIONS_UPDATED",
        resource_type="project",
        resource_id=str(project_id),
        user_id=current_user.id,
        actor_email=current_user.email,
        project_id=project_id,
        details={"mapped_count": len(set(payload.connection_ids))},
        ip_address=request.client.host if request.client else "",
    )
    await db.commit()
    return await list_project_connections(project_id, current_user, db)
