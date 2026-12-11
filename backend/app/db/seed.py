# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.permissions import DEFAULT_ROLE_DEFINITIONS
from app.core.security import hash_password
from app.models.project import Project, ProjectMember
from app.models.role import Role
from app.models.user import User
from app.services.audit import record_audit_event


async def _get_or_create_role(db: AsyncSession, role_def: dict) -> Role:
    existing = await db.scalar(select(Role).where(Role.name == role_def["name"]))
    if existing:
        # Ensure newly added permission keys (e.g., reports.export) exist on seeded system roles
        perms = dict(existing.permissions or {})
        changed = False
        for k, v in role_def["permissions"].items():
            if k not in perms:
                perms[k] = v
                changed = True
        if changed:
            existing.permissions = perms
            await db.flush()
        return existing
    role = Role(
        name=role_def["name"],
        description=role_def["description"],
        is_system=role_def["is_system"],
        permissions=dict(role_def["permissions"]),
    )
    db.add(role)
    await db.flush()
    return role


async def _get_or_create_user(
    db: AsyncSession,
    *,
    email: str,
    full_name: str,
    password: str,
    is_superadmin: bool = False,
) -> User:
    existing = await db.scalar(select(User).where(User.email == email))
    if existing:
        return existing
    user = User(
        email=email,
        full_name=full_name,
        password_hash=hash_password(password),
        is_superadmin=is_superadmin,
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


async def _get_or_create_project(
    db: AsyncSession,
    *,
    name: str,
    slug: str,
    description: str,
    created_by_id,
) -> tuple[Project, bool]:
    existing = await db.scalar(select(Project).where(Project.slug == slug))
    if existing:
        return existing, False
    project = Project(
        name=name,
        slug=slug,
        description=description,
        default_alert_emails=[],
        is_active=True,
        created_by=created_by_id,
    )
    db.add(project)
    await db.flush()
    return project, True


async def _ensure_membership(db: AsyncSession, *, project_id, user_id, role_id) -> None:
    existing = await db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
    )
    if not existing:
        db.add(ProjectMember(project_id=project_id, user_id=user_id, role_id=role_id))
        await db.flush()


async def seed_defaults(db: AsyncSession) -> None:
    """Idempotently seed RBAC roles, initial Superadmin, and isolated sample Projects."""
    roles_by_name: dict[str, Role] = {}
    for role_def in DEFAULT_ROLE_DEFINITIONS:
        role = await _get_or_create_role(db, role_def)
        roles_by_name[role.name] = role

    admin = await _get_or_create_user(
        db,
        email=settings.bootstrap_admin_email,
        full_name="Teliv Superadmin",
        password=settings.bootstrap_admin_password,
        is_superadmin=True,
    )
    pm_alpha = await _get_or_create_user(
        db,
        email="pm.alpha@teliv.io",
        full_name="Team A Manager",
        password="TelivPM#2026!",
    )
    tester_alpha = await _get_or_create_user(
        db,
        email="tester.alpha@teliv.io",
        full_name="Team A Tester",
        password="TelivTester#2026!",
    )
    tester_beta = await _get_or_create_user(
        db,
        email="tester.beta@teliv.io",
        full_name="Team B Tester",
        password="TelivBeta#2026!",
    )

    alpha, alpha_created = await _get_or_create_project(
        db,
        name="Project Alpha",
        slug="project-alpha",
        description="Core Financial Warehouse & ETL Reconciliation (Team A).",
        created_by_id=admin.id,
    )
    beta, beta_created = await _get_or_create_project(
        db,
        name="Project Beta",
        slug="project-beta",
        description="Customer Data Platform & Lakehouse DQ (Team B).",
        created_by_id=admin.id,
    )

    await _ensure_membership(db, project_id=alpha.id, user_id=admin.id, role_id=roles_by_name["Superadmin"].id)
    await _ensure_membership(db, project_id=beta.id, user_id=admin.id, role_id=roles_by_name["Superadmin"].id)
    await _ensure_membership(db, project_id=alpha.id, user_id=pm_alpha.id, role_id=roles_by_name["Project Manager"].id)
    await _ensure_membership(db, project_id=alpha.id, user_id=tester_alpha.id, role_id=roles_by_name["Tester"].id)
    await _ensure_membership(db, project_id=beta.id, user_id=tester_beta.id, role_id=roles_by_name["Tester"].id)

    if alpha_created:
        await record_audit_event(
            db,
            action="PROJECT_CREATED",
            resource_type="project",
            resource_id=str(alpha.id),
            user_id=admin.id,
            actor_email=admin.email,
            project_id=alpha.id,
            details={"name": alpha.name, "slug": alpha.slug},
        )
    if beta_created:
        await record_audit_event(
            db,
            action="PROJECT_CREATED",
            resource_type="project",
            resource_id=str(beta.id),
            user_id=admin.id,
            actor_email=admin.email,
            project_id=beta.id,
            details={"name": beta.name, "slug": beta.slug},
        )

    await db.commit()
