# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import uuid
from collections import Counter, defaultdict

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, has_any_project_permission, require_project_access
from app.api.routes.runs import _describe_dataset
from app.db.session import get_db
from app.models.audit_log import AuditLog
from app.models.connection import Connection
from app.models.project import ProjectMember
from app.models.schedule import Schedule
from app.models.test_case import TestCase
from app.models.test_run import TestRun
from app.models.test_suite import TestSuite
from app.schemas import AnalyticsSummary, AuditLogPage, AuditLogRead, ProjectOverviewResponse, TestRunRead
from app.models.user import User

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


async def _enforce_analytics_scope(project_id: uuid.UUID | None, current_user: User) -> None:
    if project_id is not None:
        if current_user.is_superadmin or has_any_project_permission(current_user, "analytics.view_global"):
            return
        await require_project_access(project_id, current_user, "analytics.view_project")
        return

    if not current_user.is_superadmin and not has_any_project_permission(current_user, "analytics.view_global"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Global analytics requires Superadmin or analytics.view_global",
        )


@router.get("/audit-logs", response_model=AuditLogPage)
async def get_audit_logs(
    project_id: uuid.UUID | None = Query(default=None),
    action: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AuditLogPage:
    """Return paginated audit events strictly scoped to project_id or global admin."""
    await _enforce_analytics_scope(project_id, current_user)

    stmt = select(AuditLog).order_by(AuditLog.created_at.desc())
    if project_id is not None:
        stmt = stmt.where(AuditLog.project_id == project_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)

    all_rows = (await db.scalars(stmt)).all()
    page_rows = all_rows[offset : offset + limit]
    return AuditLogPage(
        total=len(all_rows),
        items=[AuditLogRead.model_validate(row) for row in page_rows],
    )


@router.get("/summary", response_model=AnalyticsSummary)
async def get_analytics_summary(
    project_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AnalyticsSummary:
    """Compute activity metrics, per-user event counts, and daily timeline buckets."""
    await _enforce_analytics_scope(project_id, current_user)

    stmt = select(AuditLog).order_by(AuditLog.created_at.asc())
    if project_id is not None:
        stmt = stmt.where(AuditLog.project_id == project_id)
    rows = (await db.scalars(stmt)).all()

    member_stmt = select(ProjectMember)
    if project_id is not None:
        member_stmt = member_stmt.where(ProjectMember.project_id == project_id)
    members = (await db.scalars(member_stmt)).all()

    action_counts = Counter(r.action for r in rows)
    user_counts = Counter(r.actor_email or "system" for r in rows)
    day_counts: dict[str, int] = defaultdict(int)
    for r in rows:
        day_counts[r.created_at.strftime("%Y-%m-%d")] += 1

    user_activity = [
        {"email": email, "events": count}
        for email, count in user_counts.most_common(10)
    ]
    timeline = [{"date": day, "events": count} for day, count in sorted(day_counts.items())]

    return AnalyticsSummary(
        total_events=len(rows),
        active_users=len({r.actor_email for r in rows if r.actor_email}),
        project_members=len({m.user_id for m in members}),
        action_breakdown=dict(action_counts),
        user_activity=user_activity,
        timeline=timeline,
    )


@router.get("/overview", response_model=ProjectOverviewResponse)
async def get_project_overview(
    project_id: uuid.UUID = Query(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProjectOverviewResponse:
    """Return live project KPIs (runs, pass rate, active suites, active schedules) and recent runs."""
    await require_project_access(project_id, current_user)

    all_runs = list(
        (
            await db.scalars(
                select(TestRun).where(TestRun.project_id == project_id).order_by(TestRun.created_at.desc())
            )
        ).all()
    )
    completed = [r for r in all_runs if r.status in ("PASS", "FAIL", "ERROR")]
    passed = sum(1 for r in completed if r.status == "PASS")
    pass_rate = round((passed / len(completed)) * 100.0, 2) if completed else None

    suites = (await db.scalars(select(TestSuite.id).where(TestSuite.project_id == project_id))).all()
    schedules = (
        await db.scalars(
            select(Schedule.id).where(Schedule.project_id == project_id, Schedule.is_active.is_(True))
        )
    ).all()

    recent_rows = all_runs[:10]
    tc_ids = list({r.test_case_id for r in recent_rows})
    tcs = (await db.scalars(select(TestCase).where(TestCase.id.in_(tc_ids)))).all() if tc_ids else []
    tc_map = {t.id: t for t in tcs}

    conn_ids = list(
        {t.source_connection_id for t in tcs} | {t.target_connection_id for t in tcs if t.target_connection_id}
    )
    conns = (await db.scalars(select(Connection).where(Connection.id.in_(conn_ids)))).all() if conn_ids else []
    conn_map = {c.id: c for c in conns}

    user_ids = list({r.executed_by for r in recent_rows if r.executed_by})
    users = (await db.scalars(select(User).where(User.id.in_(user_ids)))).all() if user_ids else []
    user_map = {u.id: u.email for u in users}

    recent_reads: list[TestRunRead] = []
    for r in recent_rows:
        tc = tc_map.get(r.test_case_id)
        src_conn = conn_map.get(tc.source_connection_id) if tc else None
        tgt_conn = conn_map.get(tc.target_connection_id) if (tc and tc.target_connection_id) else None
        item = TestRunRead.model_validate(r)
        item.test_case_name = tc.name if tc else ""
        item.test_type = tc.test_type if tc else "RECONCILIATION"
        item.source_dataset = _describe_dataset(src_conn, tc.source_config_json if tc else None)
        item.target_dataset = _describe_dataset(tgt_conn, tc.target_config_json if tc else None)
        item.executed_by_email = user_map.get(r.executed_by, "") if r.executed_by else ""
        recent_reads.append(item)

    return ProjectOverviewResponse(
        total_runs=len(all_runs),
        pass_rate_pct=pass_rate,
        active_suites=len(suites),
        active_schedules=len(schedules),
        recent_runs=recent_reads,
    )
